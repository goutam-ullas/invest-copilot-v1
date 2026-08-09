# app/evals/sector_trajectory.py
"""S1 — industry fundamental-trajectory validation harness.

Spec frozen by docs/forecasting/prereg-sector-trajectory-v1.md (committed
BEFORE any statistic; commit 49b42eb9). Nothing here may deviate from it.

Validates a deterministic industry trajectory model (shrunk persistence)
against two exactly-matched nulls (climatology, persistence) on ~20 years
of PIT, survivorship-free Sharadar ARY data:

  objects: industry-pool revenue growth (G), median-firm growth (MED),
           aggregate margin change (DM), horizons h in {1, 3} years
  anchors: Dec-31 2004..2024; PIT via datekey <= anchor (SEC filing date)
  outcomes: matched-firm sets between FY Y and FY Y+h
  train: half-A industries x anchors <= 2015 (parameter selection + residual
         calibration); verify ONE SHOT on V1 (half-A x 2016+) and V2
         (half-B x 2016+); Bonferroni alpha 0.05/6; S1 must beat BOTH nulls

Deterministic, numpy-only, zero LLM, zero network, zero DB — consumes the
one-time read-only prod extraction (s1_panel.json.gz).

CLI:
  python -m app.evals.sector_trajectory --panel s1_panel.json.gz --out DIR
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
from collections import defaultdict

import numpy as np

SEED = 20260809
N_BOOT = 4000
ALPHA_BONF = 0.05 / 6
QUANTS = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
ANCHOR_YEARS = list(range(2004, 2025))
TRAIN_LAST_YEAR = 2015
REV_FLOOR = 50e6
MIN_MATCHED = 20
MAX_SHARE = 0.5
MIN_CLIM_OBS = 5
MIN_SCALE_OBS = 8
SCALE_CLIP = (0.5, 2.0)
FLAT_BAND_PP = 0.5
W_GRID = (0.0, 0.25, 0.5, 0.75, 1.0)
K_GRID = (0.0, 0.25, 0.5)
OBJECTS = ("G", "MED", "DM")          # pool growth, median-firm growth, margin delta
HORIZONS = (1, 3)
# outcome FY completeness guard: an outcome fiscal year is usable only if its
# total panel row count >= 60% of the prior FY's (drops half-filed tail years)
FY_COMPLETENESS = 0.60


# ------------------------------------------------------------------ loading
def load_panel(path: str) -> dict:
    with gzip.open(path, "rt") as f:
        return json.load(f)


def firm_years(panel: dict) -> dict[tuple[str, int], dict]:
    """(ticker, FY) -> {datekey, reportperiod, revenue, opinc} per prereg §2:
    earliest datekey per (ticker, FY); if several reportperiods share the
    calendar year, keep the latest reportperiod."""
    sf1 = panel["sf1_ary"]
    ci = {c: i for i, c in enumerate(sf1["cols"])}
    out: dict[tuple[str, int], dict] = {}
    for r in sf1["rows"]:
        rp = r[ci["reportperiod"]]
        fy = int(rp[:4])
        key = (r[ci["ticker"]], fy)
        rec = {"datekey": r[ci["datekey"]], "reportperiod": rp,
               "revenue": r[ci["revenue"]], "opinc": r[ci["opinc"]]}
        cur = out.get(key)
        if cur is None:
            out[key] = rec
        elif rec["reportperiod"] > cur["reportperiod"]:
            out[key] = rec                      # later fiscal-year end wins
        elif rec["reportperiod"] == cur["reportperiod"] and rec["datekey"] < cur["datekey"]:
            out[key] = rec                      # earliest (original) filing
    return out


def usd_industry_map(panel: dict) -> dict[str, str]:
    tk = panel["tickers"]
    ci = {c: i for i, c in enumerate(tk["cols"])}
    out = {}
    for r in tk["rows"]:
        cur = r[ci["currency"]]
        ind = r[ci["industry"]]
        if cur == "USD" and ind:
            out[r[ci["ticker"]]] = ind
    return out


def fy_counts(fy_map: dict[tuple[str, int], dict]) -> dict[int, int]:
    c: dict[int, int] = defaultdict(int)
    for (_, fy) in fy_map:
        c[fy] += 1
    return dict(c)


def usable_outcome_years(counts: dict[int, int]) -> set[int]:
    ok = set()
    for y in sorted(counts):
        prev = counts.get(y - 1)
        if prev and counts[y] >= FY_COMPLETENESS * prev:
            ok.add(y)
        elif not prev:
            ok.add(y)
    return ok


# ------------------------------------------------- outcomes + PIT features
def matched_stats(rows0: list[dict], rows1: list[dict], h: int) -> dict | None:
    """Matched-set growth/margin stats between two FY row lists (same firms).
    rows are dicts with revenue/opinc; caller matches firms."""
    rev0 = sum(r["revenue"] for r in rows0)
    rev1 = sum(r["revenue"] for r in rows1)
    if rev0 <= 0 or rev1 <= 0:
        return None
    g = (rev1 / rev0) ** (1.0 / h) - 1.0
    firm_g = [(b["revenue"] / a["revenue"]) ** (1.0 / h) - 1.0
              for a, b in zip(rows0, rows1) if a["revenue"] > 0]
    med = float(np.median(firm_g)) if firm_g else None
    m0 = [(a, b) for a, b in zip(rows0, rows1)
          if a["opinc"] is not None and b["opinc"] is not None]
    dm = None
    if m0:
        r0 = sum(a["revenue"] for a, _ in m0)
        r1 = sum(b["revenue"] for _, b in m0)
        if r0 > 0 and r1 > 0:
            dm = (sum(b["opinc"] for _, b in m0) / r1
                  - sum(a["opinc"] for a, _ in m0) / r0) * 100.0  # pp
    return {"G": g, "MED": med, "DM": dm, "n": len(rows0)}


class Panel:
    """Industry-level outcomes + PIT features per the prereg."""

    def __init__(self, panel: dict):
        self.fy = firm_years(panel)
        self.ind_of = usd_industry_map(panel)
        counts = fy_counts(self.fy)
        self.ok_years = usable_outcome_years(counts)
        self.fy_counts = counts
        # firms per (industry, FY), USD only
        by_ind_fy: dict[tuple[str, int], list[tuple[str, dict]]] = defaultdict(list)
        for (tkr, y), rec in self.fy.items():
            ind = self.ind_of.get(tkr)
            if ind:
                by_ind_fy[(ind, y)].append((tkr, rec))
        self.by_ind_fy = by_ind_fy
        self.industries = sorted({i for (i, _) in by_ind_fy})

    def outcome(self, ind: str, y: int, h: int) -> dict | None:
        """Matched-set outcome FY y -> y+h; eligibility (rev floor) at year y."""
        if (y + h) not in self.ok_years:
            return None
        a = {t: r for t, r in self.by_ind_fy.get((ind, y), [])
             if r["revenue"] >= REV_FLOOR}
        b = {t: r for t, r in self.by_ind_fy.get((ind, y + h), [])}
        common = sorted(set(a) & set(b))
        if len(common) < MIN_MATCHED:
            return None
        rows0 = [a[t] for t in common]
        rows1 = [b[t] for t in common]
        total = sum(r["revenue"] for r in rows0)
        if total <= 0 or max(r["revenue"] for r in rows0) / total > MAX_SHARE:
            return None
        st = matched_stats(rows0, rows1, h)
        if st is None:
            return None
        st["drop_rate"] = 1.0 - len(common) / max(1, len(a))
        return st

    def pit_growth_series(self, ind: str, anchor_year: int,
                          which: str) -> list[float]:
        """Known-at-anchor adjacent-FY matched growth series (which: G|MED).
        Anchor = Dec-31 anchor_year; a firm-year is known if datekey <= anchor."""
        cutoff = f"{anchor_year}-12-31"
        known: dict[int, dict[str, dict]] = defaultdict(dict)
        for tkr, rec in [(t, r) for y0 in range(anchor_year - 30, anchor_year + 1)
                         for (t, r) in self.by_ind_fy.get((ind, y0), [])]:
            if rec["datekey"] <= cutoff:
                known[int(rec["reportperiod"][:4])][tkr] = rec
        out = []
        for y in sorted(known):
            if (y - 1) not in known:
                continue
            a = {t: r for t, r in known[y - 1].items()
                 if r["revenue"] >= REV_FLOOR}
            common = sorted(set(a) & set(known[y]))
            if len(common) < MIN_MATCHED:
                continue
            st = matched_stats([a[t] for t in common],
                               [known[y][t] for t in common], 1)
            if st and st[which if which != "MED" else "MED"] is not None:
                out.append(st["G"] if which == "G" else st["MED"])
        return out

    def pit_margin_series(self, ind: str, anchor_year: int) -> list[float]:
        cutoff = f"{anchor_year}-12-31"
        out = []
        for y in range(anchor_year - 30, anchor_year + 1):
            rows = [r for _, r in self.by_ind_fy.get((ind, y), [])
                    if r["datekey"] <= cutoff and r["revenue"] >= REV_FLOOR
                    and r["opinc"] is not None]
            rev = sum(r["revenue"] for r in rows)
            if len(rows) >= MIN_MATCHED and rev > 0:
                out.append(sum(r["opinc"] for r in rows) / rev * 100.0)
        return out


# ------------------------------------------------------------ model + nulls
def centers(feat: dict, obj: str, w: float, k: float) -> float | None:
    """Prereg §4 centers. feat: {'g3','clim_mean','m','m5'} for the object."""
    if obj in ("G", "MED"):
        if feat.get("g3") is None or feat.get("clim_mean") is None:
            return None
        return (1 - w) * feat["clim_mean"] + w * feat["g3"]
    if feat.get("m") is None or feat.get("m5") is None:
        return None
    return k * (feat["m5"] - feat["m"])


def features_for(panel: Panel, ind: str, y: int, obj: str) -> dict | None:
    if obj in ("G", "MED"):
        series = panel.pit_growth_series(ind, y, obj)
        if len(series) < 3:
            return None
        g3 = float((np.prod([1 + g for g in series[-3:]])) ** (1 / 3) - 1)
        clim = series if len(series) >= MIN_CLIM_OBS else None
        if clim is None:
            return None
        return {"g3": g3, "clim_mean": float(np.mean(clim)),
                "clim": list(clim)}
    ms = panel.pit_margin_series(ind, y)
    if len(ms) < MIN_CLIM_OBS:
        return None
    return {"m": ms[-1], "m5": float(np.mean(ms[-5:])), "clim": list(ms)}


def null_center(feat: dict, obj: str, null: str) -> float | None:
    if obj in ("G", "MED"):
        return feat["clim_mean"] if null == "N1" else feat["g3"]
    return 0.0                                  # margins: both nulls predict 0pp


# --------------------------------------------------------- scoring helpers
def crps_quantiles(qs: np.ndarray, realized: float) -> float:
    """2x mean pinball over QUANTS (the house quantile-decomposition CRPS)."""
    total = 0.0
    for tau, q in zip(QUANTS, qs):
        e = realized - q
        total += (tau * e) if e >= 0 else ((tau - 1.0) * e)
    return 2.0 * total / len(QUANTS)


def year_block_boot(diffs_by_year: dict[int, list[float]], block: int,
                    seed_key: int) -> dict:
    """One-sided p that mean paired diff < 0 (S1 better), resampling anchor
    YEARS in consecutive blocks (circular)."""
    years = sorted(diffs_by_year)
    T = len(years)
    rng = np.random.default_rng([SEED, seed_key])
    n_blocks = int(math.ceil(T / block))
    means = np.empty(N_BOOT)
    yearsum = {y: (float(np.sum(diffs_by_year[y])), len(diffs_by_year[y]))
               for y in years}
    for b in range(N_BOOT):
        starts = rng.integers(0, T, size=n_blocks)
        tot = cnt = 0.0
        picked = 0
        for s in starts:
            for j in range(block):
                if picked >= T:
                    break
                yy = years[(s + j) % T]
                tv, tn = yearsum[yy]
                tot += tv
                cnt += tn
                picked += 1
        means[b] = tot / cnt if cnt else np.nan
    means = means[np.isfinite(means)]
    point = float(np.mean([d for ds in diffs_by_year.values() for d in ds]))
    p_one = float(max((means >= 0).mean(), 1.0 / N_BOOT))  # H1: mean < 0
    return {"mean_diff": point, "p_one": min(p_one, 1.0),
            "ci95": [float(np.percentile(means, 2.5)),
                     float(np.percentile(means, 97.5))],
            "se": float(np.std(means, ddof=1)), "n_years": T,
            "n_cells": int(sum(len(d) for d in diffs_by_year.values()))}


# ----------------------------------------------------------------- pipeline
def build_cells(panel: Panel) -> list[dict]:
    """All (industry, anchor_year, object, horizon) cells with features +
    realized outcomes. Deterministic, no model applied yet."""
    cells = []
    for ind in panel.industries:
        for y in ANCHOR_YEARS:
            oc = {h: panel.outcome(ind, y, h) for h in HORIZONS}
            feats = {obj: features_for(panel, ind, y, obj) for obj in OBJECTS}
            for obj in OBJECTS:
                for h in HORIZONS:
                    o = oc[h]
                    if o is None or o.get(obj) is None or feats[obj] is None:
                        continue
                    cells.append({"industry": ind, "year": y, "obj": obj,
                                  "h": h, "feat": feats[obj],
                                  "realized": float(o[obj]),
                                  "drop_rate": o["drop_rate"],
                                  "n_matched": o["n"]})
    return cells


def split_industries(cells: list[dict]) -> tuple[set, set]:
    inds = sorted({c["industry"] for c in cells})
    return set(inds[0::2]), set(inds[1::2])


def partition(cells, half: set, years) -> list[dict]:
    return [c for c in cells if c["industry"] in half and c["year"] in years]


def select_params(train: list[dict]) -> dict:
    """Train-only selection of w (G/MED) and kappa (DM) per (obj, h) by MAE."""
    sel = {}
    for obj in OBJECTS:
        grid = W_GRID if obj != "DM" else K_GRID
        for h in HORIZONS:
            tc = [c for c in train if c["obj"] == obj and c["h"] == h]
            best, best_mae = None, None
            for g in grid:
                errs = []
                for c in tc:
                    w, k = (g, 0.0) if obj != "DM" else (0.0, g)
                    ctr = centers(c["feat"], obj, w, k)
                    if ctr is not None:
                        errs.append(abs(c["realized"] - ctr))
                if errs:
                    mae = float(np.mean(errs))
                    if best_mae is None or mae < best_mae:
                        best, best_mae = g, mae
            sel[(obj, h)] = {"param": best if best is not None else 0.0,
                             "train_mae": best_mae, "n_train": len(tc)}
    return sel


def _center_for(c: dict, arm: str, sel: dict) -> float | None:
    obj, h = c["obj"], c["h"]
    if arm == "S1":
        p = sel[(obj, h)]["param"]
        w, k = (p, 0.0) if obj != "DM" else (0.0, p)
        return centers(c["feat"], obj, w, k)
    return null_center(c["feat"], obj, arm)


def calibrate(train: list[dict], sel: dict) -> dict:
    """Train residual quantiles per (arm, obj, h) + per-industry scales."""
    cal = {}
    for arm in ("S1", "N1", "N2"):
        for obj in OBJECTS:
            for h in HORIZONS:
                tc = [c for c in train if c["obj"] == obj and c["h"] == h]
                res, by_ind = [], defaultdict(list)
                for c in tc:
                    ctr = _center_for(c, arm, sel)
                    if ctr is None:
                        continue
                    r = c["realized"] - ctr
                    res.append(r)
                    by_ind[c["industry"]].append(r)
                if len(res) < MIN_SCALE_OBS:
                    continue
                res = np.asarray(res)
                pooled_sd = float(res.std(ddof=1)) or 1e-9
                scales = {i: float(np.clip(np.std(v, ddof=1) / pooled_sd,
                                           *SCALE_CLIP))
                          for i, v in by_ind.items() if len(v) >= MIN_SCALE_OBS}
                cal[(arm, obj, h)] = {
                    "qres": [float(np.quantile(res, q)) for q in QUANTS],
                    "scales": scales}
    return cal


def score_cells(cells: list[dict], sel: dict, cal: dict) -> list[dict]:
    """Attach per-arm CRPS + quantiles to each cell (any partition)."""
    out = []
    for c in cells:
        row = dict(c)
        del row["feat"]
        ok = True
        for arm in ("S1", "N1", "N2"):
            key = (arm, c["obj"], c["h"])
            ctr = _center_for(c, arm, sel)
            if ctr is None or key not in cal:
                ok = False
                break
            scale = cal[key]["scales"].get(c["industry"], 1.0)
            qs = np.asarray([ctr + scale * r for r in cal[key]["qres"]])
            row[f"{arm}_center"] = ctr
            row[f"{arm}_crps"] = crps_quantiles(qs, c["realized"])
            row[f"{arm}_q10"], row[f"{arm}_q90"] = float(qs[1]), float(qs[5])
        if ok:
            out.append(row)
    return out


def direction(x: float) -> str:
    if x > FLAT_BAND_PP:
        return "expand"
    if x < -FLAT_BAND_PP:
        return "contract"
    return "flat"


_LABEL_IDX = {"TRAIN": 0, "V1": 1, "V2": 2}


def _seed_key(label: str, obj: str, h: int, null: str) -> int:
    """Deterministic bootstrap seed component (str hash() is randomized per
    process and must never be used for seeding)."""
    return (((_LABEL_IDX[label] * len(OBJECTS) + OBJECTS.index(obj)) * 4
             + HORIZONS.index(h)) * 2 + ("N1", "N2").index(null))


def evaluate_partition(scored: list[dict], label: str) -> dict:
    """Per (obj, h): paired CRPS diffs vs both nulls + coverage + direction."""
    res = {}
    for obj in OBJECTS:
        for h in HORIZONS:
            pc = [c for c in scored if c["obj"] == obj and c["h"] == h]
            if not pc:
                continue
            entry = {"n_cells": len(pc),
                     "mean_crps": {a: float(np.mean([c[f"{a}_crps"] for c in pc]))
                                   for a in ("S1", "N1", "N2")},
                     "coverage80_S1": float(np.mean(
                         [c["S1_q10"] <= c["realized"] <= c["S1_q90"]
                          for c in pc]))}
            for null in ("N1", "N2"):
                diffs = defaultdict(list)
                for c in pc:
                    diffs[c["year"]].append(c["S1_crps"] - c[f"{null}_crps"])
                entry[f"vs_{null}"] = year_block_boot(
                    diffs, block=(1 if h == 1 else 3),
                    seed_key=_seed_key(label, obj, h, null))
            if obj == "DM":
                entry["dir_hit"] = {
                    a: float(np.mean([direction(c[f"{a}_center"])
                                      == direction(c["realized"])
                                      for c in pc]))
                    for a in ("S1", "N1", "N2")}
            res[f"{obj}_h{h}"] = entry
    return res


def verdicts(v1: dict, v2: dict) -> dict:
    out = {}
    passes = 0
    for obj in OBJECTS:
        for h in HORIZONS:
            k = f"{obj}_h{h}"
            e1, e2 = v1.get(k), v2.get(k)
            ok = False
            if e1 and e2:
                ok = all(
                    e[f"vs_{n}"]["mean_diff"] < 0
                    and e[f"vs_{n}"]["p_one"] <= ALPHA_BONF
                    for e in (e1, e2) for n in ("N1", "N2"))
                cov_ok = all(0.70 <= e["coverage80_S1"] <= 0.90
                             for e in (e1, e2))
                ok = ok and cov_ok
            out[k] = "PASS" if ok else "FAIL"
            passes += int(ok)
    out["_summary"] = {"passes": passes, "of": 6,
                       "s1_dead": passes < 3}
    return out


def cohort_descriptive(panel_raw: dict, scored_verify: list[dict]) -> dict:
    """Descriptive (§6): sector-level base-rate cohort quantiles as a
    forecast for MED cells in verify. Not a gate."""
    brc = panel_raw["base_rate_cohorts"]
    ci = {c: i for i, c in enumerate(brc["cols"])}
    import ast
    cohort_q: dict[tuple[str, int], dict] = {}
    for r in brc["rows"]:
        if (r[ci["cohort_level"]] == "sector" and r[ci["metric"]] == "rev_cagr"
                and r[ci["horizon_yrs"]] in (1, 3) and r[ci["quantiles_json"]]):
            raw_q = r[ci["quantiles_json"]]
            try:      # stored as python-repr in the extract; JSON in some rows
                q = json.loads(raw_q) if isinstance(raw_q, str) and \
                    raw_q.lstrip().startswith('{"') else ast.literal_eval(raw_q)
                cohort_q[(r[ci["sector"]], int(r[ci["horizon_yrs"]]))] = q
            except Exception:
                pass
    tk = panel_raw["tickers"]
    ti = {c: i for i, c in enumerate(tk["cols"])}
    ind_sector = {}
    for r in tk["rows"]:
        if r[ti["industry"]] and r[ti["sector"]]:
            ind_sector[r[ti["industry"]]] = r[ti["sector"]]
    per_h = {}
    for h in HORIZONS:
        rows = [c for c in scored_verify if c["obj"] == "MED" and c["h"] == h]
        crps_c, crps_s1 = [], []
        for c in rows:
            q = cohort_q.get((ind_sector.get(c["industry"], ""), h))
            if not q or not isinstance(q, dict):
                continue
            try:
                qs = np.asarray([float(q[f"p{int(round(t * 100))}"])
                                 for t in QUANTS])
            except Exception:
                continue
            crps_c.append(crps_quantiles(qs, c["realized"]))
            crps_s1.append(c["S1_crps"])
        if crps_c:
            per_h[f"MED_h{h}"] = {
                "n": len(crps_c),
                "cohort_mean_crps": float(np.mean(crps_c)),
                "s1_mean_crps_same_cells": float(np.mean(crps_s1))}
    return per_h


def run_all(panel_path: str, out_dir: str) -> dict:
    raw = load_panel(panel_path)
    panel = Panel(raw)
    cells = build_cells(panel)
    half_a, half_b = split_industries(cells)
    train_years = [y for y in ANCHOR_YEARS if y <= TRAIN_LAST_YEAR]
    verify_years = [y for y in ANCHOR_YEARS if y > TRAIN_LAST_YEAR]
    train = partition(cells, half_a, train_years)
    sel = select_params(train)
    cal = calibrate(train, sel)
    v1_cells = score_cells(partition(cells, half_a, verify_years), sel, cal)
    v2_cells = score_cells(partition(cells, half_b, verify_years), sel, cal)
    train_scored = score_cells(train, sel, cal)
    v1 = evaluate_partition(v1_cells, "V1")
    v2 = evaluate_partition(v2_cells, "V2")
    verd = verdicts(v1, v2)
    result = {
        "meta": {
            "prereg": "prereg-sector-trajectory-v1.md", "seed": SEED,
            "n_industries": len({c["industry"] for c in cells}),
            "half_a": sorted(half_a), "half_b": sorted(half_b),
            "n_cells_total": len(cells), "n_train": len(train),
            "n_v1": len(v1_cells), "n_v2": len(v2_cells),
            "fy_counts": panel.fy_counts,
            "usable_outcome_years": sorted(panel.ok_years),
            "selected_params": {f"{o}_h{h}": sel[(o, h)]
                                for o in OBJECTS for h in HORIZONS},
        },
        "train_eval": evaluate_partition(train_scored, "TRAIN"),
        "V1": v1, "V2": v2, "verdicts": verd,
        "cohort_descriptive": cohort_descriptive(raw, v1_cells + v2_cells),
    }
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "sector_trajectory_final.json"), "w") as f:
        json.dump(result, f, indent=1, default=float)
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = run_all(a.panel, a.out)
    print(json.dumps({"verdicts": res["verdicts"],
                      "params": res["meta"]["selected_params"]}, indent=1))


if __name__ == "__main__":
    main()

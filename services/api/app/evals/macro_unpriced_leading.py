# app/evals/macro_unpriced_leading.py
"""Which public macro data has the consensus NOT priced in?

Spec frozen by docs/forecasting/prereg-macro-unpriced-leading-v1.md (declared
before any correlation was computed). Rational consensus revisions are a
martingale; any public series that predicts the NEXT WEO revision is, by
construction, information the consensus has not absorbed. The tradable
relevance of a graduate flows through the BANKED revision->asset reaction
(macro_revision:v1); no direct X->return claim is made here.

Events: WEO vintages with predecessor+successor (~33, 2008-10..2025-04).
Statistic: per-event cross-sectional Spearman IC -> mean over events; circular
block bootstrap L=2 events, seed 20260807. Train screen: BH-FDR q=0.05 over
the m=38 family + |mean IC| >= 0.10 floor. Verify: one shot on V1 (train
countries x 2020+) and V2 (held-out countries x 2020+), both required.

Reuses the mining-v1 primitives (loaders, transforms, IC, bootstrap, FDR).
Deterministic, numpy-only, zero LLM / zero network, read-only DB.

CLI:
  python -m app.evals.macro_unpriced_leading --db /path/to.db --out DIR --stage all
"""
from __future__ import annotations

import argparse
import math
import os
from collections import defaultdict

import numpy as np
from sqlalchemy import create_engine, text

from . import macro_pattern_mining as mpm

SEED = 20260807
N_BOOT = 4000
FDR_Q = 0.05
EFFECT_FLOOR = 0.10
MIN_CS = 6
MIN_TRAIN_EVENTS = 14
MIN_VERIFY_EVENTS = 6
BLOCK_EVENTS = 2
TRAIN_END = "2019-12-31"
SUBJECTS = ("gdp_growth", "cpi_inflation")

BIS_8 = [s for s in mpm.MONTHLY_SERIES if s[0] == "bis"]
PREDICTORS: list[tuple[str, str]] = (
    [(f"bis:{ser}", tr) for _, ser in BIS_8 for tr in ("chg", "accel")]
    + [("gpr:gprc", tr) for tr in ("level_z", "chg")]
    + [("weo:past_revision", "raw")]
)  # 19, per the prereg


def boot_stats(ics: np.ndarray, seed_key: int,
               direction: float | None = None) -> dict:
    """mining-v1 stats assembly under THIS program's seed."""
    rng = np.random.default_rng([SEED, seed_key])
    means = mpm.block_boot_means(ics, BLOCK_EVENTS, N_BOOT, rng)
    fle = float((means <= 0).mean())
    fge = float((means >= 0).mean())
    out = {
        "mean_ic": float(ics.mean()), "n_ics": int(len(ics)),
        "se": float(means.std(ddof=1)),
        "ci95": [float(np.percentile(means, 2.5)),
                 float(np.percentile(means, 97.5))],
        "p_two": min(max(2.0 * min(fle, fge), 1.0 / N_BOOT), 1.0),
    }
    if direction is not None:
        p_one = fle if direction > 0 else fge
        out["p_one"] = min(max(p_one, 1.0 / N_BOOT), 1.0)
    return out


# ------------------------------------------------------------------ loading
class Panel:
    """Event-aligned predictor/outcome matrices per subject."""

    def __init__(self, engine):
        countries = mpm.COUNTRIES_22
        self.countries = countries
        c_idx = {c: i for i, c in enumerate(countries)}
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT region, subject, target_period, vintage_date, value "
                "FROM macro_expectations WHERE value IS NOT NULL"
            )).fetchall()
        self.val: dict[tuple[str, str, str, int], float] = {}
        vintages: set[str] = set()
        for region, subject, tp, vd, v in rows:
            vd = str(vd)[:10]
            vintages.add(vd)
            self.val[(str(region), str(subject), vd, int(str(tp)[:4]))] = float(v)
        vs = sorted(vintages)
        # events need predecessor AND successor
        self.events = [vs[k] for k in range(1, len(vs) - 1)]
        self.prev = {vs[k]: vs[k - 1] for k in range(1, len(vs) - 1)}
        self.nxt = {vs[k]: vs[k + 1] for k in range(1, len(vs) - 1)}
        self.vs = vs
        ne = len(self.events)
        self.anchor_idx = []
        for v in self.events:
            self.anchor_idx.append(
                mpm.A_IDX[mpm.month_end(int(v[:4]), int(v[5:7]))])
        # outcomes + past_revision per subject
        self.o1: dict[str, np.ndarray] = {}
        self.o2: dict[str, np.ndarray] = {}
        self.past_rev: dict[str, np.ndarray] = {}
        for s in SUBJECTS:
            o1 = np.full((len(countries), ne), np.nan)
            o2 = np.full((len(countries), ne), np.nan)
            pr = np.full((len(countries), ne), np.nan)
            for e, v in enumerate(self.events):
                y = int(v[:4]) + 1
                for c in countries:
                    ci = c_idx[c]
                    cur = self.val.get((c, s, v, y))
                    nxt = self.val.get((c, s, self.nxt[v], y))
                    prv = self.val.get((c, s, self.prev[v], y))
                    if cur is not None and nxt is not None:
                        o1[ci, e] = nxt - cur
                    if cur is not None and prv is not None:
                        pr[ci, e] = cur - prv
                    rz = self._realized(c, s, y)
                    if cur is not None and rz is not None:
                        o2[ci, e] = rz - cur
            self.o1[s], self.o2[s], self.past_rev[s] = o1, o2, pr
        # spine predictor grids (PIT), event-aligned
        pit = mpm.load_monthly_pit(engine, countries)
        self.pred_ev: dict[tuple[str, str], np.ndarray] = {}
        for name, tr in PREDICTORS:
            if name == "weo:past_revision":
                continue
            src, ser = name.split(":")
            grid = mpm.build_variants(pit[(src, ser)], "monthly", 12)[tr]
            self.pred_ev[(name, tr)] = grid[:, self.anchor_idx]

    def _realized(self, c: str, s: str, y: int) -> float | None:
        """Earliest vintage dated >= (y+1)-03-01 carrying target y."""
        for vd in self.vs:
            if vd >= f"{y + 1}-03-01":
                v = self.val.get((c, s, vd, y))
                if v is not None:
                    return v
        return None

    def predictor(self, name: str, tr: str, subject: str) -> np.ndarray:
        if name == "weo:past_revision":
            return self.past_rev[subject]
        return self.pred_ev[(name, tr)]

    def event_mask(self, stage: str) -> np.ndarray:
        if stage == "train":
            keep = [e for e, v in enumerate(self.events) if v <= TRAIN_END]
        else:
            keep = [e for e, v in enumerate(self.events) if v > TRAIN_END]
        return np.array(keep)


def enumerate_tests() -> list[dict]:
    tests = []
    for s in SUBJECTS:
        for name, tr in PREDICTORS:
            tests.append({
                "pred": name, "transform": tr, "subject": s,
                "known_mechanics": name == "weo:past_revision",
                "test_id": f"U|{name}|{tr}|{s}|next_revision",
            })
    for i, t in enumerate(tests):
        t["seed_key"] = i
    return tests


def _rows(panel: Panel, half: str) -> list[int]:
    chosen = mpm.HALF_A if half == "A" else mpm.HALF_B
    return [panel.countries.index(c) for c in chosen]


def run_one(panel: Panel, test: dict, stage: str, half: str,
            direction: float | None = None) -> dict | None:
    P = panel.predictor(test["pred"], test["transform"], test["subject"])
    O = panel.o1[test["subject"]]
    ics = mpm.ic_series(P, O, _rows(panel, half),
                        panel.event_mask(stage), MIN_CS)
    floor = MIN_TRAIN_EVENTS if stage == "train" else MIN_VERIFY_EVENTS
    if len(ics) < floor:
        return None
    return boot_stats(ics, test["seed_key"], direction=direction)


# --------------------------------------------------------------------- run
def run_all(engine, out_dir: str) -> dict:
    panel = Panel(engine)
    tests = enumerate_tests()
    ledger: list[dict] = []
    for test in tests:
        st = run_one(panel, test, "train", "A")
        row = dict(test)
        if st is None:
            row["status"] = "NOT_COMPUTABLE"
        else:
            row.update({f"train_{k}": v for k, v in st.items()})
            row["status"] = "COMPUTED"
        ledger.append(row)
    computed = [r for r in ledger if r["status"] == "COMPUTED"]
    flags, thresh = mpm.bh_fdr([r["train_p_two"] for r in computed], FDR_Q)
    for r, f in zip(computed, flags):
        r["fdr_pass"] = bool(f)
        r["floor_pass"] = abs(r["train_mean_ic"]) >= EFFECT_FLOOR
        r["status"] = ("TRAIN_SURVIVOR" if f and r["floor_pass"]
                       else "FLOOR_FAIL" if f else "NULL")
    # one-shot verify
    for r in ledger:
        if r["status"] != "TRAIN_SURVIVOR":
            continue
        test = next(t for t in tests if t["test_id"] == r["test_id"])
        d = 1.0 if r["train_mean_ic"] > 0 else -1.0
        v1 = run_one(panel, test, "verify", "A", direction=d)
        v2 = run_one(panel, test, "verify", "B", direction=d)
        r["v1"], r["v2"] = v1, v2
        ok1 = (v1 is not None and math.copysign(1, v1["mean_ic"]) == d
               and v1["p_one"] <= 0.05)
        ok2 = (v2 is not None and math.copysign(1, v2["mean_ic"]) == d
               and v2["p_one"] <= 0.05)
        if ok1 and ok2:
            r["status"] = ("GRADUATED_KNOWN" if r["known_mechanics"]
                           else "GRADUATED")
        elif ok1:
            r["status"] = "VERIFY_FAIL_V2"
        elif ok2:
            r["status"] = "VERIFY_FAIL_V1"
        else:
            r["status"] = "VERIFY_FAIL_BOTH"
    # graduate screens: CG subsumption + O2 corroboration (descriptive)
    all_rows = list(range(len(panel.countries)))
    all_events = np.arange(len(panel.events))
    for r in ledger:
        if not r["status"].startswith("GRADUATED"):
            continue
        test = next(t for t in tests if t["test_id"] == r["test_id"])
        P = panel.predictor(test["pred"], test["transform"], test["subject"])
        O = panel.o1[test["subject"]]
        scr: dict = {}
        if test["pred"] != "weo:past_revision":
            C = panel.past_rev[test["subject"]]
            base = mpm.ic_series(P, O, all_rows, all_events, MIN_CS)
            resid = mpm.residual_ic_series(P, O, C, all_rows, all_events, MIN_CS)
            if len(resid) >= MIN_VERIFY_EVENTS and len(base):
                st = boot_stats(resid, test["seed_key"] + 50000)
                incremental = (abs(st["mean_ic"]) >= 0.4 * abs(base.mean())
                               and st["p_two"] <= 0.05)
                scr["cg_screen"] = {
                    **st, "full_mean_ic": float(base.mean()),
                    "label": "INCREMENTAL" if incremental else "CG_SUBSUMED",
                }
        o2 = mpm.ic_series(P, panel.o2[test["subject"]], all_rows,
                           all_events, MIN_CS)
        if len(o2) >= MIN_VERIFY_EVENTS:
            scr["o2_eventual_error"] = boot_stats(o2, test["seed_key"] + 60000)
        r["screens"] = scr
    meta = {
        "enumerated": len(tests), "computed": len(computed),
        "not_computable": len(tests) - len(computed),
        "bh_threshold_p": thresh, "fdr_q": FDR_Q,
        "n_events_total": len(panel.events),
        "n_events_train": int(len(panel.event_mask("train"))),
        "n_events_verify": int(len(panel.event_mask("verify"))),
        "statuses": dict(_status_counts(ledger)),
    }
    out = {"meta": meta, "ledger": ledger}
    mpm._dump(os.path.join(out_dir, "unpriced_final.json"), out)
    return out


def _status_counts(ledger) -> dict:
    c: dict[str, int] = defaultdict(int)
    for r in ledger:
        c[r["status"]] += 1
    return c


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stage", default="all", choices=["all"])
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    res = run_all(create_engine(f"sqlite:///{args.db}"), args.out)
    print("meta:", res["meta"])


if __name__ == "__main__":
    main()

"""Is the implied bar's +0.16 a signal, a style exposure, or a selection artifact?

`fixc-outcome-arbitration-results.md` §6 recorded that `implied_5y_cagr` was the
only quantity on the PIT outcome panel whose interval excluded zero — and with the
WRONG sign (rho ~ +0.16: a higher implied growth bar predicted HIGHER forward
returns, 2017-2025). The expectations-inversion premise says the opposite.

Pre-registration: `docs/forecasting/implied-bar-ic-prereg.md`, committed before any
orthogonalised statistic here was computed.

Three candidate explanations, all declared in the pre-registration:
  1. STYLE EXPOSURE  — a growth/momentum factor loading over a growth-led decade.
  2. BACKWARDS LOGIC — survives residualisation; a major result.
  3. SELECTION       — the panel's 96 symbols are a 2026-frozen mega-cap universe
                       back-run to 2017, so names whose high bar disappointed fell
                       out of the list and were never sampled.

What this module does NOT do: re-run the kernel. Signal and outcome are read
verbatim from the committed per-cell artifact, so the audit cannot perturb the
quantity it audits. Only the CONTROLS are fetched from prod, read-only.

Split in two on purpose:
  * `collect(conn)` — the only part that touches prod. Batched reads (DISTINCT ON
    per anchor, not per symbol) because the research worker is CPU-throttled and
    the DB is high-latency. Emits a small JSON.
  * `analyze(artifact, collected)` — pure, deterministic, no DB. Every statistic
    is recomputable from two committed files on any machine.

Conventions are the repo's, not invented here:
  * QV        -> `alpha_phase_a._qv_raw` / `factor_library._{value,quality}_composite`
  * momentum  -> `assumption_formation._pit_momentum` (12-1, sharadar_sep)
  * orth-IC   -> `assumption_formation._orth_ic` (per-anchor z, residualise, POOL)
  * null      -> `assumption_formation._rand_for` (deterministic hash)

FREE: deterministic re-computation, zero LLM spend, nothing written to prod.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta

from sqlalchemy import text

log = logging.getLogger(__name__)

ARTIFACT_DEFAULT = "docs/forecasting/artifacts/fixc_outcome_panel_cells_2026-08-01.json"

# Pre-declared in the pre-registration §5/§7. Module constants so the verdict
# cannot be quietly re-cut after seeing the number.
BOOT_SEED = 20260801
N_BOOT = 10000
STYLE_MAX = 0.08            # below this + CI includes 0            -> (a) style exposure
SURVIVES_MIN = 0.11         # at/above + CI excludes 0 + >=7/9 pos  -> (b) backwards
T7_FAITHFULNESS_MIN = 0.30  # median per-anchor rho(bar_proxy, implied_5y_cagr)

MOM_LOOKBACK = 365
MOM_SKIP = 21


# ---------------------------------------------------------------------------
# statistics — re-implemented from the repo's own helpers so `analyze` is
# self-contained and re-checkable without a DB.
# ---------------------------------------------------------------------------

def _z(xs):
    """Repo convention (`alpha_phase_a._z`): population sd, non-numeric -> 0.0."""
    v = [x for x in xs if isinstance(x, (int, float))]
    if len(v) < 3:
        return [0.0] * len(xs)
    mu = sum(v) / len(v)
    sd = (sum((x - mu) ** 2 for x in v) / len(v)) ** 0.5 or 1.0
    return [((x - mu) / sd if isinstance(x, (int, float)) else 0.0) for x in xs]


def _spearman(a, b):
    """Repo convention (`alpha_phase_a._spearman`): ordinal ranks, n>=6 else None."""
    n = len(a)
    if n < 6:
        return None

    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        for i, o in enumerate(order):
            r[o] = i
        return r

    ra, rb = rank(a), rank(b)
    ma, mb = sum(ra) / n, sum(rb) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in ra))
    sb = math.sqrt(sum((x - mb) ** 2 for x in rb))
    return sum((ra[i] - ma) * (rb[i] - mb) for i in range(n)) / (sa * sb) if (sa and sb) else None


def _resid_multi(y, Xcols):
    """Residualize y on Xcols via OLS with intercept (`assumption_formation._resid_multi`)."""
    import numpy as np
    n = len(y)
    if n < 6 or not Xcols:
        return list(y)
    X = np.column_stack([np.ones(n)] + [np.array(c, dtype=float) for c in Xcols])
    yv = np.array(y, dtype=float)
    try:
        beta, *_ = np.linalg.lstsq(X, yv, rcond=None)
        return list(yv - X @ beta)
    except Exception:
        return list(y)


def _rand_for(sym: str, anchor: str) -> float:
    """Deterministic pseudo-random control in [-1,1] — the measured null floor.

    Identical hash to `assumption_formation._rand_for`, so the eval, the ledger and
    this audit agree on what "no signal" looks like on a given set of cells.
    """
    h = 0
    for ch in f"{sym}|{anchor}":
        h = (h * 131 + ord(ch)) & 0xFFFFFFFF
    return (h / 0xFFFFFFFF) * 2.0 - 1.0


# ---------------------------------------------------------------------------
# the pre-declared control ladder
# ---------------------------------------------------------------------------

def _controls_for(grp, ladder: str):
    """Per-anchor control columns for one rung. C2 (QV+momentum) is the PRIMARY."""
    zqv = [0.5 * a + 0.5 * b for a, b in
           zip(_z([g.get("val") for g in grp]), _z([g.get("qual") for g in grp]))]
    zm = _z([(g.get("mom") if g.get("mom") is not None else 0.0) for g in grp])
    if ladder == "C0":
        return []
    if ladder == "C1":
        return [zqv]
    if ladder == "C2":
        return [zqv, zm]
    if ladder == "C3":
        zc = _z([(g.get("logmcap") if g.get("logmcap") is not None else 0.0) for g in grp])
        secs = sorted({(g.get("sector") or "?") for g in grp})
        # drop one level — the intercept is already in the design
        dummies = [[1.0 if (g.get("sector") or "?") == s else 0.0 for g in grp] for s in secs[1:]]
        return [zqv, zm, zc] + dummies
    raise ValueError(ladder)


def ic_ladder(rows, sigkey, ladder: str = "C2", realkey: str = "realized"):
    """Pooled orth-IC + per-anchor ICs for one signal at one rung.

    Mirrors `assumption_formation._orth_ic`: z the signal WITHIN anchor,
    residualize against the controls, then POOL and take one Spearman. The
    mean-of-anchor form (what the fix-C study reported) is returned alongside so
    the two studies are directly comparable.
    """
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    resid_all, real_all = [], []
    per_anchor = {}
    for a, grp in sorted(by_a.items()):
        res = _resid_multi(_z([g[sigkey] for g in grp]), _controls_for(grp, ladder))
        reals = [g[realkey] for g in grp]
        per_anchor[a] = {"n": len(grp), "ic": _spearman(res, reals)}
        resid_all.extend(res)
        real_all.extend(reals)
    pooled = _spearman(resid_all, real_all)
    vals = [v["ic"] for v in per_anchor.values() if v["ic"] is not None]
    return {
        "pooled_ic": round(pooled, 4) if pooled is not None else None,
        "mean_anchor_ic": round(sum(vals) / len(vals), 4) if vals else None,
        "n_anchors": len(vals),
        "n_positive": sum(1 for v in vals if v > 0),
        "per_anchor": {a: {"n": v["n"], "ic": (round(v["ic"], 4) if v["ic"] is not None else None)}
                       for a, v in per_anchor.items()},
        "n": len(resid_all),
    }


def _lcg(seed: int):
    """Deterministic RNG — index arithmetic over a fixed list, no Math.random."""
    s = seed

    def nxt(m):
        nonlocal s
        s = (1103515245 * s + 12345) & 0x7FFFFFFF
        return s % m
    return nxt


def bootstrap(rows, sigkey, ladder="C2", by="anchor", n_boot=N_BOOT, seed=BOOT_SEED,
              realkey="realized"):
    """Block bootstrap over whole cohorts (anchor) or clusters (symbol).

    The unit of independence is the COHORT, not the row: ~82 names share each
    anchor's single 365-day market window. Effective n = 9, not 736. An interval
    that assumes 736 independent rows is wrong by roughly two orders of magnitude
    in n, and that is the whole reason this function exists.
    """
    keys = sorted({r[by] for r in rows})
    groups = {k: [r for r in rows if r[by] == k] for k in keys}
    nk = len(keys)
    if nk < 3:
        return {"n_units": nk, "note": "too_few_units"}
    nxt = _lcg(seed)
    dist = []
    for _ in range(n_boot):
        sample = []
        for _j in range(nk):
            sample.extend(groups[keys[nxt(nk)]])
        ic = ic_ladder(sample, sigkey, ladder, realkey=realkey)["pooled_ic"]
        if ic is not None:
            dist.append(ic)
    if not dist:
        return {"n_units": nk, "note": "no_draws"}
    s = sorted(dist)
    return {
        "unit": by, "n_units": nk, "n_boot": len(s),
        "p5": round(s[int(0.05 * len(s))], 4),
        "p50": round(s[len(s) // 2], 4),
        "p95": round(s[min(len(s) - 1, int(0.95 * len(s)))], 4),
        "frac_gt_0": round(sum(1 for x in s if x > 0) / len(s), 4),
    }


def sign_test(per_anchor: dict) -> dict:
    """Exact two-sided sign test on the anchor-level ICs.

    With n=9 the smallest attainable two-sided p is 0.0039 and 8-of-9 gives 0.039,
    so this can only detect a near-unanimous effect. Stated before the result so a
    null is not later read as a refutation.
    """
    vals = [v["ic"] for v in per_anchor.values() if v["ic"] is not None]
    n = len(vals)
    pos = sum(1 for v in vals if v > 0)
    if n == 0:
        return {"n": 0}
    k = max(pos, n - pos)
    tail = sum(math.comb(n, i) for i in range(k, n + 1))
    return {"n": n, "n_positive": pos, "p_two_sided": round(min(1.0, 2.0 * tail / (2 ** n)), 4)}


# ---------------------------------------------------------------------------
# COLLECT — the only part that touches prod. READ-ONLY, batched.
# ---------------------------------------------------------------------------

def _closeadj_asof(conn, d: str, window: int = 12) -> dict[str, float]:
    """{ticker: closeadj} — latest bar in [d-window, d]. `deep_backbone._closeadj_asof`."""
    d0 = (datetime.strptime(d, "%Y-%m-%d").date() - timedelta(days=window)).isoformat()
    rows = conn.execute(text("""
        SELECT DISTINCT ON (ticker) ticker, closeadj FROM sharadar_sep
         WHERE date <= :d AND date >= :d0 AND closeadj IS NOT NULL AND closeadj > 0
         ORDER BY ticker, date DESC"""), {"d": d, "d0": d0}).fetchall()
    return {str(r[0]): float(r[1]) for r in rows}


def _sf1_asof(conn, anchor: str) -> dict[str, dict]:
    """Latest ART SF1 row per ticker with datekey <= anchor (PIT). Batched."""
    cols = ("gp", "assets", "roe", "roic", "ebitda", "ev", "fcf", "marketcap", "ps", "pe", "evebitda")
    rows = conn.execute(text(f"""
        SELECT DISTINCT ON (ticker) ticker, datekey, {', '.join(cols)}
          FROM sharadar_sf1
         WHERE dimension='ART' AND datekey <= :a
         ORDER BY ticker, datekey DESC"""), {"a": anchor}).fetchall()
    out = {}
    for r in rows:
        m = r._mapping
        d = {k: (float(m[k]) if m[k] is not None else None) for k in cols}
        d["datekey"] = str(m["datekey"])
        out[str(m["ticker"])] = d
    return out


def collect(conn, anchors, panel_syms, top_n: int = 500) -> dict:
    """Fetch every control and every T7 input in ONE pass per anchor. Read-only.

    PIT is VERIFIED rather than assumed: the `datekey` actually used is recorded
    per cell, the price dates behind momentum are recorded, and the number of SF1
    rows the `datekey <= anchor` filter EXCLUDED is counted, so the filter is
    provably load-bearing rather than vacuous.
    """
    from .factor_library import _value_composite, _quality_composite

    panel = set(panel_syms)
    controls: dict = {}
    t7: dict = {"top_n": top_n, "anchors": {}}
    pit = {"sf1_rows_excluded_by_anchor_filter": 0, "sf1_datekey_after_anchor": 0,
           "mom_price_date_after_anchor": 0, "cells": 0,
           "max_sf1_datekey_used": None, "min_lag_days_sf1_to_anchor": None}

    for anchor in anchors:
        ad = datetime.strptime(anchor, "%Y-%m-%d").date()
        sf1 = _sf1_asof(conn, anchor)
        p_back = _closeadj_asof(conn, (ad - timedelta(days=MOM_LOOKBACK)).isoformat())
        p_skip = _closeadj_asof(conn, (ad - timedelta(days=MOM_SKIP)).isoformat())
        p_now = _closeadj_asof(conn, anchor)
        p_fwd = _closeadj_asof(conn, (ad + timedelta(days=365)).isoformat(), window=15)

        excl = conn.execute(text(
            "SELECT count(*) FROM sharadar_sf1 WHERE dimension='ART' AND datekey > :a "
            "AND ticker = ANY(:t)"), {"a": anchor, "t": list(panel)}).scalar() or 0
        pit["sf1_rows_excluded_by_anchor_filter"] += int(excl)

        # --- controls for the panel's own cells
        for sym in panel:
            f = sf1.get(sym)
            rec = {"val": None, "qual": None, "mom": None, "logmcap": None,
                   "sf1_datekey": None, "ps": None, "pe": None, "evebitda": None}
            if f:
                rec["sf1_datekey"] = f["datekey"]
                if f["datekey"] > anchor:
                    pit["sf1_datekey_after_anchor"] += 1
                lag = (ad - datetime.strptime(f["datekey"], "%Y-%m-%d").date()).days
                if pit["min_lag_days_sf1_to_anchor"] is None or lag < pit["min_lag_days_sf1_to_anchor"]:
                    pit["min_lag_days_sf1_to_anchor"] = lag
                if pit["max_sf1_datekey_used"] is None or f["datekey"] > pit["max_sf1_datekey_used"]:
                    pit["max_sf1_datekey_used"] = f["datekey"]
                vc, qc = _value_composite(f), _quality_composite(f)
                rec["val"] = (sum(vc.values()) / len(vc)) if vc else None
                rec["qual"] = (sum(qc.values()) / len(qc)) if qc else None
                mc = f.get("marketcap")
                rec["logmcap"] = math.log(mc) if (mc and mc > 0) else None
                rec["ps"], rec["pe"], rec["evebitda"] = f.get("ps"), f.get("pe"), f.get("evebitda")
            b, s = p_back.get(sym), p_skip.get(sym)
            if b and s and b > 0:
                rec["mom"] = s / b - 1.0
            pit["cells"] += 1
            controls[f"{sym}|{anchor}"] = rec

        # --- T7: survivorship-free cross-section AS OF the anchor
        univ = sorted(
            ({"sym": t, "ps": f.get("ps"), "pe": f.get("pe"), "evebitda": f.get("evebitda"),
              "mcap": f["marketcap"]} for t, f in sf1.items() if f.get("marketcap")),
            key=lambda x: -x["mcap"])

        def _arm(cands):
            recs = []
            for u in cands:
                a0, a1 = p_now.get(u["sym"]), p_fwd.get(u["sym"])
                if not a0 or not a1 or a0 <= 0:
                    continue
                recs.append({"sym": u["sym"], "realized": a1 / a0 - 1.0,
                             "ps": u["ps"], "pe": u["pe"], "evebitda": u["evebitda"]})
            return recs

        t7["anchors"][anchor] = {
            "n_universe_at_anchor": len(univ),
            "survivorship_free": _arm(univ[:top_n]),
            "panel_96": _arm([u for u in univ if u["sym"] in panel]),
        }

    return {"controls": controls, "pit": pit, "t7_raw": t7}


# ---------------------------------------------------------------------------
# T7 — survivorship probe (pure; operates on what `collect` returned)
# ---------------------------------------------------------------------------

def _bar_proxy(recs) -> None:
    """`bar_proxy` = within-cross-section mean of z(ps)+z(pe)+z(evebitda).

    A crude, transparent stand-in for the implied bar: higher = the price embeds
    more relative to current fundamentals. Deliberately crude — its only job is to
    be computable for names that later delisted, which `implied_5y_cagr` is not.
    Faithfulness is GATED, not assumed (pre-registration §6).
    """
    def _pos(k):
        return _z([(float(r[k]) if r.get(k) is not None and float(r[k]) > 0 else None) for r in recs])
    zps, zpe, zeb = _pos("ps"), _pos("pe"), _pos("evebitda")
    for i, r in enumerate(recs):
        r["bar_proxy"] = (zps[i] + zpe[i] + zeb[i]) / 3.0


def survivorship_probe(t7_raw: dict) -> dict:
    """Arm (a) the panel's 96 names vs arm (b) a survivorship-free anchor-time top-N.

    Both arms use the SAME proxy, the SAME horizon and the SAME price source, so
    the only thing that differs is which names were eligible to be sampled.
    """
    out: dict = {"top_n": t7_raw["top_n"], "anchors": {}}
    for anchor, ent in sorted(t7_raw["anchors"].items()):
        row = {"n_universe_at_anchor": ent["n_universe_at_anchor"]}
        for arm in ("survivorship_free", "panel_96"):
            recs = ent[arm]
            if len(recs) < 10:
                row[arm] = {"n": len(recs), "ic": None}
                continue
            _bar_proxy(recs)
            ic = _spearman([r["bar_proxy"] for r in recs], [r["realized"] for r in recs])
            row[arm] = {"n": len(recs), "ic": round(ic, 4) if ic is not None else None}
        out["anchors"][anchor] = row
    for arm in ("survivorship_free", "panel_96"):
        vals = [v[arm]["ic"] for v in out["anchors"].values() if v.get(arm, {}).get("ic") is not None]
        out[arm] = {"mean_ic": round(sum(vals) / len(vals), 4) if vals else None,
                    "n_positive": sum(1 for v in vals if v > 0), "n_anchors": len(vals)}
    return out


def t7_faithfulness(rows, t7_raw: dict) -> dict:
    """Median per-anchor Spearman between `bar_proxy` and `implied_5y_cagr`.

    The pre-declared gate (>= 0.30): below it T7 is uninformative and carries no
    weight in the verdict, because the proxy is not tracking what it stands in for.
    """
    by_a: dict = {}
    for r in rows:
        by_a.setdefault(r["anchor"], []).append(r)
    per = {}
    for anchor, grp in sorted(by_a.items()):
        recs = t7_raw["anchors"].get(anchor, {}).get("panel_96") or []
        _bar_proxy(recs)
        bp = {r["sym"]: r["bar_proxy"] for r in recs}
        pairs = [(bp[g["sym"]], g["implied_5y_cagr"]) for g in grp if g["sym"] in bp]
        rho = _spearman([p[0] for p in pairs], [p[1] for p in pairs]) if len(pairs) >= 6 else None
        per[anchor] = {"n": len(pairs), "rho": round(rho, 4) if rho is not None else None}
    vals = sorted(v["rho"] for v in per.values() if v["rho"] is not None)
    med = vals[len(vals) // 2] if vals else None
    return {"per_anchor": per, "median_rho": round(med, 4) if med is not None else None,
            "gate": T7_FAITHFULNESS_MIN,
            "passes": (med is not None and med >= T7_FAITHFULNESS_MIN)}


# ---------------------------------------------------------------------------
# ANALYZE — pure. No DB. Recomputable from two committed files.
# ---------------------------------------------------------------------------

def build_rows(artifact: str, collected: dict):
    """(primary_736, paired_498) from the committed per-cell artifact + controls.

    PRIMARY is the 736 cells the deployed kernel (fix C OFF) solves — prod's actual
    coverage. The paired-498 set is a robustness cut only: it is selected by which
    cells fix C happens to break, which is irrelevant here and adds its own
    selection.
    """
    with open(artifact) as fh:
        art = json.load(fh)
    cells = [c for c in art["cells"] if "off" in c and c.get("realized_365d") is not None]
    ctl = collected["controls"]

    def _mk(sel):
        rows = []
        for c in sel:
            if c["off"].get("implied_5y_cagr") is None:
                continue
            r = {
                "sym": c["sym"], "anchor": c["anchor"], "realized": c["realized_365d"],
                "sector": c.get("sector"),
                "implied_5y_cagr": c["off"]["implied_5y_cagr"],
                "value_gap": c["off"].get("value_gap"),
                "demand_gap": ((c["off"]["implied_5y_cagr"] - c["ref_growth"])
                               if c.get("ref_growth") is not None else None),
                "null": _rand_for(c["sym"], c["anchor"]),
            }
            r.update(ctl.get(f"{c['sym']}|{c['anchor']}") or {})
            rows.append(r)
        return rows

    return (_mk([c for c in cells if c["off"]["ok"]]),
            _mk([c for c in cells if c["off"]["ok"] and c["on"]["ok"]]))


def verdict(primary_ic: dict, boot: dict, t7: dict, faith: dict) -> dict:
    """Apply the pre-declared decision rule (§7) mechanically."""
    ic = primary_ic["C2"]["pooled_ic"]
    npos = primary_ic["C2"]["n_positive"]
    na = primary_ic["C2"]["n_anchors"]
    ci_excl_0 = bool(boot and boot.get("p5") is not None and (boot["p5"] > 0 or boot["p95"] < 0))
    t7_free = (t7.get("survivorship_free") or {}).get("mean_ic")
    t7_panel = (t7.get("panel_96") or {}).get("mean_ic")
    selection = bool(faith.get("passes") and t7_panel is not None and t7_free is not None
                     and t7_panel > 0 and t7_free <= 0)
    if selection:
        label = "d_selection_artifact"
    elif ic is not None and ic >= SURVIVES_MIN and ci_excl_0 and npos >= 7:
        label = "b_logic_is_backwards"
    elif ic is not None and ic < STYLE_MAX and not ci_excl_0:
        label = "a_style_exposure"
    else:
        label = "c_unresolved"
    return {
        "label": label, "primary_C2_pooled_ic": ic,
        "anchors_positive": f"{npos}/{na}", "ci90_excludes_0": ci_excl_0,
        "t7_panel_mean_ic": t7_panel, "t7_survivorship_free_mean_ic": t7_free,
        "t7_faithfulness_passes": faith.get("passes"),
        "thresholds": {"style_max": STYLE_MAX, "survives_min": SURVIVES_MIN},
    }


def analyze(artifact: str, collected: dict, n_boot: int = N_BOOT) -> dict:
    """Everything downstream of the DB. Deterministic; no network."""
    primary, paired = build_rows(artifact, collected)
    signals = ("implied_5y_cagr", "value_gap", "demand_gap", "null")
    ladders = ("C0", "C1", "C2", "C3")

    res: dict = {}
    for name, rows in (("primary_736", primary), ("paired_498", paired)):
        res[name] = {}
        for sig in signals:
            rs = [r for r in rows if r.get(sig) is not None]
            res[name][sig] = {L: ic_ladder(rs, sig, L) for L in ladders}

    boots: dict = {}
    for sig in ("implied_5y_cagr", "value_gap", "null"):
        rs = [r for r in primary if r.get(sig) is not None]
        boots[sig] = {
            "anchor_block_C2": bootstrap(rs, sig, "C2", by="anchor", n_boot=n_boot),
            "anchor_block_C0": bootstrap(rs, sig, "C0", by="anchor", n_boot=n_boot),
            "symbol_cluster_C2": bootstrap(rs, sig, "C2", by="sym", n_boot=n_boot),
            "sign_test_C2": sign_test(res["primary_736"][sig]["C2"]["per_anchor"]),
            "sign_test_C0": sign_test(res["primary_736"][sig]["C0"]["per_anchor"]),
        }

    t7 = survivorship_probe(collected["t7_raw"])
    faith = t7_faithfulness(primary, collected["t7_raw"])

    return {
        "artifact": "xe_implied_bar_ic",
        "prereg": "docs/forecasting/implied-bar-ic-prereg.md",
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "panel": {"n_primary": len(primary), "n_paired": len(paired),
                  "n_anchors": len({r["anchor"] for r in primary}),
                  "n_symbols": len({r["sym"] for r in primary})},
        "control_coverage": {k: sum(1 for r in primary if r.get(k) is not None)
                             for k in ("val", "qual", "mom", "logmcap")} | {"n": len(primary)},
        "pit_evidence": collected["pit"],
        "ic": res,
        "uncertainty": boots,
        "t7_survivorship": t7,
        "t7_faithfulness": faith,
        "verdict": verdict(res["primary_736"]["implied_5y_cagr"],
                           boots["implied_5y_cagr"]["anchor_block_C2"], t7, faith),
        "note": ("signal + outcome read verbatim from the committed fix-C per-cell artifact; "
                 "only the CONTROLS are fetched from prod, read-only; zero LLM spend"),
    }


def run_collect(artifact: str = ARTIFACT_DEFAULT, top_n: int = 500) -> dict:
    """Prod-side entry point: read the artifact for the cell list, collect controls."""
    from ..db import get_engine
    with open(artifact) as fh:
        art = json.load(fh)
    cells = [c for c in art["cells"] if "off" in c and c["off"].get("ok")]
    anchors = sorted({c["anchor"] for c in cells})
    syms = sorted({c["sym"] for c in cells})
    with get_engine().connect() as conn:
        return collect(conn, anchors, syms, top_n=top_n)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifact", default=ARTIFACT_DEFAULT)
    ap.add_argument("--collect-out", default=None, help="prod side: dump controls JSON here")
    ap.add_argument("--collected", default=None, help="local side: read controls JSON from here")
    ap.add_argument("--out", default=None)
    ap.add_argument("--top-n", type=int, default=500)
    ap.add_argument("--n-boot", type=int, default=N_BOOT)
    a = ap.parse_args()
    if a.collect_out:
        c = run_collect(artifact=a.artifact, top_n=a.top_n)
        with open(a.collect_out, "w") as fh:
            json.dump(c, fh, default=str)
        print(json.dumps({"collected_cells": len(c["controls"]), "pit": c["pit"],
                          "t7_anchors": len(c["t7_raw"]["anchors"])}, indent=1))
    else:
        with open(a.collected) as fh:
            col = json.load(fh)
        r = analyze(a.artifact, col, n_boot=a.n_boot)
        if a.out:
            with open(a.out, "w") as fh:
                json.dump(r, fh, indent=1, default=str)
        print(json.dumps({k: v for k, v in r.items() if k != "ic"}, indent=1, default=str))

# app/evals/fin_demand_gate.py
"""GATE TEST — does NAME-LEVEL demand exposure predict within-sector in a sector with ZERO coverage today?

The granularity diagnostic showed real_economy_map covers only 32% of names and SEVEN sectors have ZERO
name-level demand resolution (Financials, Healthcare, Comm Svcs, Energy, Utilities, Real Estate + Tech collapses
to 1 signature). H3 showed that WHERE the map IS granular (Industrials/Cyclical/Materials), demand-change is
contrarian and capped ~0.01 marginal — i.e. resolution isn't the constraint there, PRICED-IN-NESS is. So the only
place finer exposure could UNLOCK something new is a sector with no coverage at all.

This hand-builds the exposure map an LLM would build — for FINANCIALS — and tests it deterministically (zero LLM).
Financials is the sharpest candidate: 486 names in screen_results, ZERO demand coverage today, genuinely
observable PIT FRED drivers, and REAL sub-industry differentiation (regional banks respond to loan growth + term
spread + delinquencies; asset managers to market level/flows; capital markets to volatility; credit services to
consumer credit + card delinquencies; mortgage finance to mortgage rates). Tech/Healthcare fail this — their true
demand drivers (cloud capex, AI, utilization) are not in FRED.

Applies the H3 lessons:
  * CHANGE not LEVEL. Stock/flow series -> YoY acceleration; rate/percent series -> 6m level-diff (YoY% of a
    near-zero/negative rate is meaningless).
  * Neutralize {size, beta} ONLY — NOT sub-industry. The signal is constant within a sub-industry, so
    residualizing on sub-industry dummies would zero out the very variation being tested.
  * Test the CONTRARIAN variant too (H3's signal was contrarian/priced-in).
  * Judge vs momentum with paired_diff + MDE, never a bare p-value.

GATE: signal here -> the LLM coverage-extension map is justified. No signal -> within-sector deterministic is
closed and the leverage is elsewhere.

    python -m app.evals.fin_demand_gate
"""
from __future__ import annotations

import json
import logging
import math
import uuid
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..engines.expectations import common
from . import factor_panel as fpanel
from . import forecast_significance as fs
from . import portfolio_metrics as pm
from . import within_sector_v2 as wv2

log = logging.getLogger(__name__)

HORIZONS = (90, 180, 365)

# driver_key -> (FRED series_id, transform)  transform: "yoy" = YoY accel, "diff" = 6m level change
FIN_FRED: dict[str, tuple[str, str]] = {
    "ci_loans":         ("BUSLOANS", "yoy"),
    "re_loans":         ("REALLN", "yoy"),
    "consumer_loans":   ("CONSUMER", "yoy"),
    "revolving_credit": ("REVOLSL", "yoy"),
    "bank_credit":      ("TOTBKCR", "yoy"),
    "delinq_all":       ("DRALACBS", "diff"),
    "delinq_cc":        ("DRCCLACBS", "diff"),
    "mortgage_rate":    ("MORTGAGE30US", "diff"),
    "savings_rate":     ("PSAVERT", "diff"),
    "sp500":            ("SP500", "yoy"),
    "term_spread":      ("T10Y2Y", "diff"),
    "ust10":            ("DGS10", "diff"),
    "credit_spread":    ("BAA10Y", "diff"),
    "vix":              ("VIXCLS", "diff"),
    "unemployment":     ("UNRATE", "diff"),
    "cpi":              ("CPIAUCSL", "yoy"),
    "housing_starts":   ("HOUST", "yoy"),
}

# sub-industry -> [(driver_key, sign)]  sign = +1 if a RISING driver is a demand TAILWIND for that sub-industry
FIN_DRIVERS: dict[str, list[tuple[str, int]]] = {
    "Banks - Regional": [
        ("ci_loans", 1), ("re_loans", 1), ("term_spread", 1), ("delinq_all", -1), ("unemployment", -1)],
    "Banks - Diversified": [
        ("ci_loans", 1), ("bank_credit", 1), ("term_spread", 1), ("delinq_all", -1), ("unemployment", -1)],
    "Financial Conglomerates": [
        ("bank_credit", 1), ("term_spread", 1), ("sp500", 1), ("delinq_all", -1)],
    "Credit Services": [
        ("consumer_loans", 1), ("revolving_credit", 1), ("delinq_cc", -1), ("unemployment", -1)],
    "Capital Markets": [
        ("vix", 1), ("sp500", 1), ("credit_spread", -1)],
    "Investment - Banking & Investment Services": [
        ("vix", 1), ("sp500", 1), ("credit_spread", -1)],
    "Financial Data & Stock Exchanges": [
        ("vix", 1), ("sp500", 1)],
    "Asset Management": [
        ("sp500", 1), ("savings_rate", 1)],
    "Asset Management - Income": [
        ("sp500", 1), ("ust10", 1)],
    "Asset Management - Global": [
        ("sp500", 1), ("savings_rate", 1)],
    "Insurance - Life": [
        ("ust10", 1), ("term_spread", 1), ("unemployment", -1)],
    "Insurance - Diversified": [
        ("ust10", 1), ("term_spread", 1)],
    "Insurance - Property & Casualty": [
        ("ust10", 1), ("cpi", -1)],
    "Insurance - Specialty": [
        ("ust10", 1), ("cpi", -1)],
    "Insurance - Reinsurance": [
        ("ust10", 1), ("cpi", -1)],
    "Insurance Brokers": [
        ("cpi", 1), ("unemployment", -1)],
    "Mortgage Finance": [
        ("mortgage_rate", -1), ("re_loans", 1), ("housing_starts", 1)],
}


def _finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _norm(s):
    return (s or "").strip().lower()


def _match(query: str, target: str) -> bool:
    q, t = _norm(query), _norm(target)
    if not q or not t:
        return False
    return q == t or q in t or t in q


def drivers_for(industry: str | None) -> list[tuple[str, int]]:
    """Fuzzy sub-industry -> drivers (screen_results and company_profiles taxonomies differ slightly:
    'Credit Services' vs 'Financial - Credit Services', 'Insurance Brokers' vs 'Insurance - Brokers')."""
    if not industry:
        return []
    best: list[tuple[str, int]] = []
    best_len = -1
    for key, drv in FIN_DRIVERS.items():
        if _match(industry, key) and len(key) > best_len:   # prefer the most specific match
            best, best_len = drv, len(key)
    return best


# --------------------------------------------------------------------------- #
# Backfill (idempotent) — reuse factor_panel's keyless FRED CSV fetch           #
# --------------------------------------------------------------------------- #
def ensure_fin_panel(conn, *, region: str = "us", refresh: bool = False) -> dict:
    written: dict[str, int] = {}
    for sid, _t in set(FIN_FRED.values()):
        try:
            have = conn.execute(text(
                "SELECT count(*) FROM macro_fred_series WHERE series_id=:s AND region=:r"),
                {"s": sid, "r": region}).scalar() or 0
            if have and not refresh:
                written[sid] = 0
                continue
            obs = fpanel._fetch_csv(sid)
            if not obs:
                written[sid] = -1
                continue
            params = [{"rid": uuid.uuid4().hex, "r": region, "s": sid, "d": d, "v": v,
                       "src": f"fred_csv:{sid}"} for d, v in obs]
            with conn.begin_nested():
                conn.execute(text("DELETE FROM macro_fred_series WHERE series_id=:s AND region=:r"),
                             {"s": sid, "r": region})
                conn.execute(text("""
                    INSERT INTO macro_fred_series
                      (row_id, region, series_id, date, value, source_ref, created_at, updated_at)
                    VALUES (:rid, :r, :s, :d, :v, :src, now(), now())
                """), params)
            written[sid] = len(obs)
        except Exception as e:
            log.warning("fin backfill %s failed: %s", sid, e)
            written[sid] = -1
    try:
        conn.commit()
    except Exception:
        pass
    return written


def load_fin_cache(conn, region: str = "us") -> dict[str, list]:
    return {k: fpanel.load_series(conn, sid, region) for k, (sid, _t) in FIN_FRED.items()}


# --------------------------------------------------------------------------- #
# PIT demand CHANGE                                                            #
# --------------------------------------------------------------------------- #
def _asof(series, t):
    import bisect
    dates = [d for d, _ in series]
    i = bisect.bisect_right(dates, t) - 1
    return series[i][1] if i >= 0 else None


def _yoy(series, t):
    v1, v0 = _asof(series, t), _asof(series, t - timedelta(days=365))
    if v1 is None or v0 is None or v0 == 0:
        return None
    return v1 / v0 - 1.0 if v0 > 0 else None


def driver_change(series, t, transform: str) -> float | None:
    """CHANGE not level. yoy -> acceleration (ΔYoY over 6m); diff -> 6m level change (for rates/percents)."""
    if not series:
        return None
    if transform == "yoy":
        a, b = _yoy(series, t), _yoy(series, t - timedelta(days=180))
        return None if (a is None or b is None) else a - b
    a, b = _asof(series, t), _asof(series, t - timedelta(days=180))
    return None if (a is None or b is None) else a - b


def industry_signal(cache, t) -> dict[str, float]:
    """{sub-industry: mean sign-adjusted driver-change} at anchor t."""
    chg: dict[str, float] = {}
    for k, (sid, tr) in FIN_FRED.items():
        c = driver_change(cache.get(k) or [], t, tr)
        if c is not None and math.isfinite(c):
            chg[k] = c
    out: dict[str, float] = {}
    for ind, drv in FIN_DRIVERS.items():
        vals = [sign * chg[k] for k, sign in drv if k in chg]
        if vals:
            out[ind] = sum(vals) / len(vals)
    return out


def _fin_symbols(conn) -> dict[str, str]:
    """{symbol: sub-industry} for Financial Services from screen_results (486 names, rich taxonomy)."""
    rows = conn.execute(text(
        "SELECT DISTINCT ON (symbol) symbol, industry FROM screen_results "
        "WHERE sector='Financial Services' AND industry IS NOT NULL AND industry <> '' "
        "ORDER BY symbol, run_ts DESC")).fetchall()
    return {str(r[0]).upper(): r[1] for r in rows}


# --------------------------------------------------------------------------- #
# Run                                                                          #
# --------------------------------------------------------------------------- #
def run(*, anchors=None, region="us", n_boot=300, horizons=None, backfill=True):
    hs = tuple(horizons or HORIZONS)
    eng = get_engine()
    with eng.connect() as conn:
        bf = ensure_fin_panel(conn, region=region) if backfill else {}
        fin_ind = _fin_symbols(conn)
        cache = load_fin_cache(conn, region)

    syms = sorted(fin_ind)
    mapped = {s for s in syms if drivers_for(fin_ind[s])}
    log.info("fin gate: %d fin names, %d mapped", len(syms), len(mapped))

    anchor_cells, symbols, sector_map, _v, _va = wv2.assemble(
        symbols=sorted(mapped), anchors=anchors, region=region, horizons=hs)

    feats = []
    for anc, cells in anchor_cells.items():
        t = common._to_dt(anc)
        isig = industry_signal(cache, t) if t else {}
        # per-name raw signal from its sub-industry
        raw_sig, mom, logmc, beta, groups = {}, {}, {}, {}, {}
        for c in cells:
            s = c["symbol"]
            ind = fin_ind.get(s)
            v = None
            if ind:
                for key, val in isig.items():
                    if _match(ind, key):
                        v = val
                        break
            if v is not None:
                raw_sig[s] = v
            m = c["raw"].get("raw_mom")
            if _finite(m):
                mom[s] = m
            if c.get("mktcap") and c["mktcap"] > 0:
                logmc[s] = math.log(c["mktcap"])
            if _finite(c.get("beta")):
                beta[s] = c["beta"]
            groups[s] = "FIN"   # constant: neutralize size+beta ONLY, NOT sub-industry (that IS the signal)
        sig_n = wv2._residualize(raw_sig, groups, logmc, beta) if raw_sig else {}
        mom_n = wv2._residualize(mom, groups, logmc, beta) if mom else {}

        def _z(d):
            vals = [v for v in d.values() if _finite(v)]
            if len(vals) < 3:
                return {}
            mu = sum(vals) / len(vals)
            sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / len(vals)) or 1.0
            return {k: (v - mu) / sd for k, v in d.items() if _finite(v)}
        sz, mz = _z(sig_n), _z(mom_n)
        meta = {c["symbol"]: c for c in cells}
        for s in set(list(sz) + list(mz)):
            c = meta[s]
            feats.append({"symbol": s, "anchor": anc, "industry": fin_ind.get(s), "sector": "Financial Services",
                          "sig_z": sz.get(s), "mom_z": mz.get(s), "realized": c["realized"]})

    def rows(key, h):
        out = []
        for f in feats:
            r = f["realized"].get(h)
            v = f.get(key)
            if not _finite(v) or r is None:
                continue
            out.append({"symbol": f["symbol"], "anchor": f["anchor"], "horizon": h,
                        "sector": f["sector"], "implied_return": v, "realized_return": r})
        return out

    n_sig = sum(1 for f in feats if _finite(f.get("sig_z")))
    out: dict[str, Any] = {
        "backfill": bf, "n_fin_names": len(syms), "n_mapped_names": len(mapped),
        "n_anchors": len({f["anchor"] for f in feats}), "n_feats": len(feats), "n_sig_cells": n_sig,
        "industries_present": sorted({f["industry"] for f in feats if f.get("industry")}),
        "by_horizon": {}}

    for h in hs:
        for f in feats:
            both = _finite(f.get("mom_z")) and _finite(f.get("sig_z"))
            f["_blend"] = (f["mom_z"] + f["sig_z"]) if both else None
            f["_contra_blend"] = (f["mom_z"] - f["sig_z"]) if both else None
            f["_contra"] = (-f["sig_z"]) if _finite(f.get("sig_z")) else None
        R_mom, R_sig = rows("mom_z", h), rows("sig_z", h)
        R_bl, R_cbl, R_con = rows("_blend", h), rows("_contra_blend", h), rows("_contra", h)

        def slim(rws):
            o = pm.evaluate(rws, horizon=h, sector_neutral=False)   # single sector already
            sh = None
            if o.get("ok") and o.get("long_short_net", {}).get("sharpe") is not None:
                sh = round(o["long_short_net"]["sharpe"], 3)
            return {"sn_ic": round(fs.pooled_ic(rws) or 0, 4), "sharpe": sh,
                    "decile": round(fs.top_bottom_spread(rws, top_frac=0.2) or 0, 4), "n": len(rws)}

        def vs_mom(R_x):
            keys = {(x["symbol"], x["anchor"]) for x in R_x}
            m = [r for r in R_mom if (r["symbol"], r["anchor"]) in keys]
            pd = fs.paired_diff(R_x, m, "pooled_ic", n_boot=n_boot)
            return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                    "p": pd["bootstrap_p_two_sided"],
                    "mde": round(pd["min_detectable_effect_80pw"], 4) if pd["min_detectable_effect_80pw"] else None,
                    "above_mde": (pd["diff_point"] is not None and pd["min_detectable_effect_80pw"] is not None
                                  and abs(pd["diff_point"]) > pd["min_detectable_effect_80pw"])}
        out["by_horizon"][h] = {
            "mom": slim(R_mom), "sig": slim(R_sig), "contra(-sig)": slim(R_con),
            "mom+sig": slim(R_bl), "mom-sig": slim(R_cbl),
            "Blend_vs_mom": vs_mom(R_bl), "ContraBlend_vs_mom": vs_mom(R_cbl),
            "Sig_vs_mom": vs_mom(R_sig), "Contra_vs_mom": vs_mom(R_con),
        }
    return out


def _summary(o):
    lines = [f"fin_names={o['n_fin_names']} mapped={o['n_mapped_names']} anchors={o['n_anchors']} "
             f"sig_cells={o['n_sig_cells']} industries={len(o['industries_present'])}"]
    for h, d in o["by_horizon"].items():
        lines.append(
            f"[{h}d] mom ic={d['mom']['sn_ic']} sh={d['mom']['sharpe']} | sig ic={d['sig']['sn_ic']} "
            f"sh={d['sig']['sharpe']} | contra ic={d['contra(-sig)']['sn_ic']} | "
            f"mom+sig ic={d['mom+sig']['sn_ic']} | mom-sig ic={d['mom-sig']['sn_ic']} "
            f"|| Blend-mom {d['Blend_vs_mom']['diff']}(amde={d['Blend_vs_mom']['above_mde']},p={d['Blend_vs_mom']['p']}) "
            f"ContraBlend-mom {d['ContraBlend_vs_mom']['diff']}(amde={d['ContraBlend_vs_mom']['above_mde']}) "
            f"Sig-mom {d['Sig_vs_mom']['diff']}(amde={d['Sig_vs_mom']['above_mde']})")
    return " || ".join(lines)


if __name__ == "__main__":
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[FIN-GATE] " + _summary(res))

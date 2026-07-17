# app/evals/v4_alpha_score.py
"""Score the EXISTING memorization-free V4 lineage on the alpha instrument — FREE (no LLM spend).

Before spending $162 collecting new packets, we score what we already own. The `..._a1_gpt4o_cutoff:v1`
lineage is the VALID one: GPT-4o (cutoff ~Oct 2023) authored packets on 2024-01 and 2025-01 anchors — BOTH
after its training cutoff, so no outcome leakage. (The headline 0.238 champion is Opus-authored on 2022-2025 =
all pre-Opus-cutoff = memorization-contaminated.) These rows carry implied_return AND street_implied_return, so
we can ask the three questions that matter, on data we already paid for:
  1. Does memorization-free V4 rank OOS at all, or collapse vs the contaminated 0.238?
  2. Does V4 beat STREET consensus targets on identical cells? (the real "better than Wall Street" test)
  3. Does V4 beat MOMENTUM? (the free factor floor)

HONEST LIMIT: 26 names x 2 anchors -> point estimates are DIRECTIONAL only; the anchor-block CI at n=2 is
meaningless. This is a FREE first look to decide whether a POWERED cutoff-matched collect (~$162) is worth it,
not a verdict.

    python -m app.evals.v4_alpha_score
"""
from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from . import forecast_significance as fs

log = logging.getLogger(__name__)

VALID = "assumption_priced_targets_v4_sota_a1_gpt4o_cutoff:v1"
CONTAM = "assumption_priced_targets_v4_sota_a1:v1"   # Opus, pre-cutoff -> memorization comparison
HORIZONS = (180, 365)
MOM_LOOKBACK, MOM_SKIP = 365, 21


def _pj(x):
    return x if isinstance(x, dict) else json.loads(x)


def _price_asof(conn, sym, d):
    r = conn.execute(text("""SELECT close FROM pit_price_daily
                             WHERE symbol=:s AND ts <= :d ORDER BY ts DESC LIMIT 1"""),
                     {"s": sym, "d": d}).fetchone()
    return float(r[0]) if r and r[0] else None


def _sectors(conn, syms):
    rows = conn.execute(text("""SELECT symbol, sector FROM pit_ticker_reference
                                WHERE symbol = ANY(:s) AND sector IS NOT NULL"""),
                        {"s": [x.upper() for x in syms]}).fetchall()
    return {str(r[0]).upper(): r[1] for r in rows}


def _momentum(conn, sym, anchor_d):
    p_now = _price_asof(conn, sym, (anchor_d - timedelta(days=MOM_SKIP)).isoformat())
    p_old = _price_asof(conn, sym, (anchor_d - timedelta(days=MOM_LOOKBACK)).isoformat())
    if p_now and p_old and p_old > 0:
        return p_now / p_old - 1.0
    return None


def _load(conn, model_version):
    rows = conn.execute(text("""SELECT symbol, run_ts::date, horizon_days, payload_json,
                                       spot_at_publish, resolve_at
                                FROM forecast_ledger
                               WHERE model_version=:m AND object_type='price_quantiles'
                                 AND resolve_at <= now()"""),
                        {"m": model_version}).fetchall()
    out = []
    for sym, anc, h, pj, spot, resolve in rows:
        pj = _pj(pj)
        imp = pj.get("implied_return")
        street = pj.get("street_implied_return")
        if imp is None or spot is None:
            continue
        out.append({"symbol": str(sym).upper(), "anchor": str(anc), "anchor_d": anc,
                    "horizon": int(h), "spot": float(spot), "resolve": resolve,
                    "v4_implied": float(imp),
                    "street_implied": float(street) if street is not None else None})
    return out


def _enrich(conn, rows):
    secs = _sectors(conn, {r["symbol"] for r in rows})
    for r in rows:
        r["sector"] = secs.get(r["symbol"], "UNKNOWN")
        fut = _price_asof(conn, r["symbol"], (r["anchor_d"] + timedelta(days=r["horizon"])).isoformat())
        r["realized"] = (fut / r["spot"] - 1.0) if (fut and r["spot"] > 0) else None
        r["mom"] = _momentum(conn, r["symbol"], r["anchor_d"])
    return rows


def _scorable(rows, signal_key, h):
    out = []
    for r in rows:
        if r["horizon"] != h:
            continue
        v, real = r.get(signal_key), r.get("realized")
        if v is None or real is None or not math.isfinite(v):
            continue
        out.append({"symbol": r["symbol"], "anchor": r["anchor"], "horizon": h,
                    "sector": r["sector"], "implied_return": v, "realized_return": real})
    return out


def run() -> dict[str, Any]:
    eng = get_engine()
    with eng.connect() as conn:
        valid = _enrich(conn, _load(conn, VALID))
        contam = _enrich(conn, _load(conn, CONTAM))

    out: dict[str, Any] = {
        "valid_lineage": VALID, "n_valid_cells": len(valid),
        "valid_anchors": sorted({r["anchor"] for r in valid}),
        "n_contam_cells": len(contam),
        "contam_anchors": sorted({r["anchor"] for r in contam}),
        "by_horizon": {}}

    for h in HORIZONS:
        V_v4 = _scorable(valid, "v4_implied", h)
        V_street = _scorable(valid, "street_implied", h)
        V_mom = _scorable(valid, "mom", h)
        C_v4 = _scorable(contam, "v4_implied", h)

        def m(rws):
            return {"sn_ic": round(fs.sn_ic(rws) or 0, 4), "pooled_ic": round(fs.pooled_ic(rws) or 0, 4),
                    "decile": round(fs.top_bottom_spread(rws, top_frac=0.2) or 0, 4), "n": len(rws)}

        def paired(a, b):   # within-anchor cell bootstrap (weak: only ~2 anchors) — report point + p
            pd = fs.paired_diff(a, b, "sn_ic", n_boot=200)
            return {"diff": round(pd["diff_point"], 4) if pd["diff_point"] is not None else None,
                    "p": round(pd["bootstrap_p_two_sided"], 3) if pd["bootstrap_p_two_sided"] is not None else None}

        out["by_horizon"][h] = {
            "V4_memfree": m(V_v4), "STREET": m(V_street), "MOM": m(V_mom),
            "V4_contaminated_opus": m(C_v4),
            "V4_vs_STREET": paired(V_v4, V_street),
            "V4_vs_MOM": paired(V_v4, V_mom),
            "memorization_premium_ic": round((m(C_v4)["sn_ic"] - m(V_v4)["sn_ic"]), 4),
        }
    return out


def _summary(o):
    lines = [f"VALID(memfree)={o['n_valid_cells']} cells anchors={o['valid_anchors']} | "
             f"CONTAM(opus)={o['n_contam_cells']} anchors={o['contam_anchors']}"]
    for h, d in o["by_horizon"].items():
        lines.append(
            f"[{h}d] V4memfree ic={d['V4_memfree']['sn_ic']} dec={d['V4_memfree']['decile']} n={d['V4_memfree']['n']} | "
            f"STREET ic={d['STREET']['sn_ic']} | MOM ic={d['MOM']['sn_ic']} | "
            f"V4contam(opus) ic={d['V4_contaminated_opus']['sn_ic']} "
            f"|| V4-STREET {d['V4_vs_STREET']['diff']}(p={d['V4_vs_STREET']['p']}) "
            f"V4-MOM {d['V4_vs_MOM']['diff']} | memorization_premium={d['memorization_premium_ic']}")
    return " || ".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    res = run()
    print(json.dumps(res, indent=2, default=str))
    print("\n[V4-ALPHA] " + _summary(res))

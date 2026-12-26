"""Phase-4 scout: does small-cap merger arb justify the quadrant's remaining ~9 weeks?

PRE-REGISTERED: `docs/forecasting/prereg-smallcap-merger-scout-v1.md`. GO/NO-GO on what to BUILD, not
an admission test and not a significance claim — see §1 there for why a power-calibrated bar was
attempted, found invalid, and deliberately not imposed.

    FULL   all cash deals (the incumbent, merger_arb:v1)
    S250   target market cap at announce < $250M
    S500   target market cap at announce < $500M
    LARGE  target market cap at announce >= $2B   (the PLACEBO)

The size filter is the ONLY difference. Every arm runs the incumbent's own machinery — same spread
caps, pendency cap, cost model, resolution rule — by monkeypatching `_load_deals` to return a
filtered deal set and otherwise calling `merger_pod.net_return_series()` untouched. A guard asserts
the unfiltered path reproduces the incumbent series EXACTLY, so any difference between arms is the
size cut and nothing else.

Deal size is PIT: `sharadar_sf1.marketcap` (ARQ) with `datekey <= announce_date`, in RAW DOLLARS.

    python scripts/scout_smallcap_merger.py
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


def _ensure_env() -> None:
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}/services/.env",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


SIZE_SQL = """
SELECT d.target_symbol, CAST(d.announce_date AS text) ad,
  (SELECT f.marketcap FROM sharadar_sf1 f
    WHERE f.ticker = d.target_symbol AND CAST(f.datekey AS text) <= CAST(d.announce_date AS text)
      AND f.marketcap IS NOT NULL AND f.dimension = 'ARQ'
    ORDER BY f.datekey DESC LIMIT 1) mc
FROM merger_arb_deals d
WHERE d.deal_type = 'cash' AND d.region = 'us'
  AND d.target_symbol IS NOT NULL AND d.announce_date IS NOT NULL
"""


def _stats(series: dict) -> dict:
    v = [series[k] for k in sorted(series)]
    n = len(v)
    if n < 12:
        return {"n_months": n}
    mu = sum(v) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in v) / (n - 1))
    peak = cum = mdd = 0.0
    for x in v:
        cum += x
        peak = max(peak, cum)
        mdd = min(mdd, cum - peak)
    return {"n_months": n, "ann_return": round(mu * 12, 5),
            "ann_vol": round(sd * math.sqrt(12), 5),
            "sharpe": round(mu / sd * math.sqrt(12), 4) if sd > 0 else None,
            "max_dd": round(mdd, 4),
            "t": round(mu / (sd / math.sqrt(n)), 3) if sd > 0 else None}


def main() -> int:
    _ensure_env()
    from sqlalchemy import text
    from app.db import get_engine
    from app.evals import merger_pod as mp

    # ---- PIT size map ---------------------------------------------------------------------
    size: dict = {}
    with get_engine().connect() as c:
        for sym, ad, mc in c.execute(text(SIZE_SQL)).fetchall():
            if mc is not None:
                size[(str(sym).upper(), str(ad)[:10])] = float(mc)
    print(f"sized deals: {len(size)}", flush=True)

    orig_load = mp._load_deals

    def make_filtered(lo: float | None, hi: float | None):
        def _f(conn, *, deal_types=mp.DEAL_TYPES, region: str = "us"):
            deals = orig_load(conn, deal_types=deal_types, region=region)
            if lo is None and hi is None:
                return deals
            out = []
            for d in deals:
                mc = size.get((str(d["target_symbol"]).upper(),
                               str(d["announce_date"])[:10]))
                if mc is None:                      # unknown size -> excluded from every SIZED arm,
                    continue                        # never silently pooled into one of them
                if lo is not None and mc < lo:
                    continue
                if hi is not None and mc >= hi:
                    continue
                out.append(d)
            return out
        return _f

    arms = {"FULL": (None, None), "S250": (None, 250e6),
            "S500": (None, 500e6), "LARGE": (2e9, None)}
    out: dict = {"arms": {}, "n_deals": {}}

    for name, (lo, hi) in arms.items():
        mp._load_deals = make_filtered(lo, hi)
        try:
            with get_engine().connect() as c:
                out["n_deals"][name] = len(mp._load_deals(c))
            ser = mp.net_return_series()
            out["arms"][name] = _stats(ser)
            out["arms"][name]["_series"] = ser
        except Exception as e:  # noqa: BLE001
            out["arms"][name] = {"error": str(e)[:200]}
        finally:
            mp._load_deals = orig_load
        st = out["arms"][name]
        print(f"  {name:6s} deals={out['n_deals'].get(name)} "
              f"sharpe={st.get('sharpe')} ret={st.get('ann_return')} "
              f"vol={st.get('ann_vol')} maxDD={st.get('max_dd')} t={st.get('t')}", flush=True)

    # ---- GUARD: the unfiltered path must reproduce the incumbent EXACTLY --------------------
    incumbent = mp.net_return_series()
    full = out["arms"].get("FULL", {}).get("_series") or {}
    same = (set(incumbent) == set(full)
            and all(abs(incumbent[k] - full[k]) < 1e-12 for k in incumbent))
    out["guard_full_reproduces_incumbent"] = bool(same)
    if not same:
        print("  ** GUARD FAILED: the filtered path does not reproduce the incumbent — every "
              "arm-to-arm difference is now uninterpretable **", flush=True)

    # ---- the PRE-DECLARED decision rule ----------------------------------------------------
    sh = {k: (out["arms"].get(k) or {}).get("sharpe") for k in arms}
    grad = (sh.get("S500") is not None and sh.get("FULL") is not None and sh.get("LARGE") is not None
            and sh["S500"] > sh["FULL"] > sh["LARGE"])
    floor = sh.get("S250") is not None and sh["S250"] >= 0.65
    nogo = ((sh.get("S500") is not None and sh.get("FULL") is not None and sh["S500"] <= sh["FULL"])
            or (sh.get("LARGE") is not None and sh.get("FULL") is not None
                and sh["LARGE"] >= sh["FULL"])
            or (sh.get("S250") is not None and sh["S250"] < 0.50))
    verdict = ("GO — proceed to 4A and the remaining strategies" if (grad and floor and same)
               else "NO-GO — quadrant thesis unsupported by the data in hand" if nogo
               else "INCONCLUSIVE — not settled; decide on other grounds, do NOT re-cut")
    out["PREREG"] = {
        "sharpes": sh,
        "gate_1_size_gradient_S500>FULL>LARGE": grad,
        "gate_2_S250_sharpe_ge_0.65": floor,
        "guard_full_reproduces_incumbent": bool(same),
        "VERDICT": verdict,
    }
    for k in out["arms"]:
        out["arms"][k].pop("_series", None)
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())

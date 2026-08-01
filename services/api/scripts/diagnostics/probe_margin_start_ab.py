# Does swapping margin_start FY_latest -> TTM move the implied-vs-consensus gap?
# READ ONLY. Compares three margin_start regimes on one frozen universe.
import os
os.environ["XE_INVERSION_BUYBACK_ENABLED"] = "1"
os.environ["XE_INVERSION_EXIT_MULTIPLE_ENABLED"] = "1"
os.environ["XE_INVERSION_QUALITY_EXIT_PREMIUM_ENABLED"] = "0"
os.environ["XE_INVERSION_QUALITY_WACC_ENABLED"] = "0"
os.environ["XE_NWC_OPERATING_ONLY"] = "0"
os.environ["XE_INVERSION_GROWTH_REINVESTMENT"] = "0"
import json, statistics as st

_ART = os.path.join(os.path.dirname(__file__), "..", "..", "docs", "forecasting",
                    "artifacts", "xe_ttm_margin_derivability_2026-08-01.json")
with open(os.path.abspath(_ART)) as _f:
    _T = json.load(_f)["per_symbol_ttm"]
# sanity-gated TTM margins only: the FY+quarter bridge mis-assembles when the
# first-match-wins concept differs between the FY and the quarterly rows, and a
# TTM/FY revenue ratio outside [0.7, 1.5] is that failure showing itself.
TTM = {s: v["ttm_ebitda_margin"] for s, v in _T.items()
       if v.get("ttm_ebitda_margin") is not None and v.get("ttm_over_fy_revenue_ratio")
       and 0.7 <= v["ttm_over_fy_revenue_ratio"] <= 1.5
       and -0.5 < v["ttm_ebitda_margin"] < 0.9}

import app.engines.expectations.expectations_inversion as XI
from app.db import get_engine

_orig_margin_now = XI._margin_now
MODE = {"m": "avg"}

def _mn(historical):
    sym = (historical.get("_symbol") or "").upper()
    if MODE["m"] == "ttm" and sym in TTM:
        return float(TTM[sym])
    if MODE["m"] == "latest":
        v = historical.get("ebitda_margin_latest")
        if v is not None and -0.50 < float(v) < 0.90:
            return float(v)
    return _orig_margin_now(historical)

XI._margin_now = _mn
SYMS = sorted(TTM.keys())
out = {}
eng = get_engine()
with eng.connect() as conn:
    for mode in ("avg", "latest", "ttm"):
        MODE["m"] = mode
        for sym in SYMS:
            r = XI.invert_expectations(sym, region="us", conn=conn, persist=False, apply_fix=True)
            out.setdefault(sym, {})[mode] = {
                "inv": r.get("invertible"), "reason": r.get("reason"),
                "i5": (r.get("implied") or {}).get("implied_5y_cagr"),
                "ms": (r.get("implied") or {}).get("margin_start"),
                "g0": (r.get("implied") or {}).get("g0"),
                "mstar": (r.get("implied") or {}).get("terminal_margin"),
                "conv": (r.get("solve") or {}).get("converged"),
                "cap": (r.get("solve") or {}).get("capped_at_bound"),
                "meth": (r.get("solve") or {}).get("method"),
            }
        print("done mode=%s" % mode, flush=True)
print("=== JSON_BEGIN ===", flush=True)
print(json.dumps(out, default=str))
print("=== JSON_END ===", flush=True)

"""R2 A/B — does the reverse-DCF inflation fix neutralize the assumptions-researcher's
"systematically bearish vs market" artifact? RESEARCH-only; reads prod, writes nothing.

MECHANISM (from the R2 diagnosis, memory `reverse-dcf-implied-growth-inflation`): the
researcher's bottom-up growth is realistic (≈ trailing), but the MARKET-implied bar was
structurally inflated (AAPL 23.5% vs 8.7% trailing). Repricing the DCF at the researcher's
realistic growth then prints WAY below spot → "overvalued / bearish" — an artifact of the
inflated bar. The three fix channels (buyback + exit-multiple + bond-proxy WACC) are
COMMON-MODE in build_pit_kernel, so enabling them lowers the market bar AND lifts the
realistic-growth repricing → the bearish gap should shrink toward 0.

METRIC (per name): bar = market implied_5y_cagr; realistic_g = researcher base growth
(mode=researcher, needs LLM creds) or trailing 5y rev CAGR (mode=proxy — the cost-free
stand-in the R2 diagnosis validated as ≈ the researcher's bottom-up). Readouts under flags
OFF vs ON: bar_gap = realistic_g − bar, value_gap = implied_price(realistic_g)/spot − 1.

PROXY-MODE CAVEATS (why the researcher mode is higher-fidelity): trailing overstates the
forward base for (a) genuine growth names that will decelerate (GOOGL/NVDA) and (b) names
with corporate-action distortions (MMM spinoff → trailing 41%). The researcher gives a
clean forward base and avoids both.

Run on the worker:
  cd /app && PYTHONPATH=. python scripts/ab_reverse_dcf_inflation_fix.py [proxy|researcher] [SYM,...]

To exercise the fix, set the three flags in the environment (default OFF = no-op):
  XE_INVERSION_BUYBACK_ENABLED=1 XE_INVERSION_EXIT_MULTIPLE_ENABLED=1 XE_INVERSION_QUALITY_WACC_ENABLED=1
This harness toggles them IN-PROCESS per condition, so it does not need the env set.
"""
from __future__ import annotations

import json
import statistics as st
import sys

from app.db import get_engine
from app.engines.expectations import expectations_inversion as inv
from app.evals import assumption_formation as af
from app.engines.forward_model import _extract_historical

MODE = sys.argv[1] if len(sys.argv) > 1 else "proxy"
SYMS = (sys.argv[2].split(",") if len(sys.argv) > 2 else
        ["AAPL", "MSFT", "KO", "PG", "PEP", "JNJ", "CSCO", "TXN",
         "DUK", "SO", "AMZN", "GOOGL", "NVDA"])
ANCHOR = sys.argv[3] if len(sys.argv) > 3 else None  # None → build_pit_kernel default


def realistic_growth(sym, conn):
    if MODE == "researcher":
        try:
            from app.engines import assumptions_researcher as ar
            ar.ASSUMPTIONS_RESEARCHER_ENABLED = True
            r = ar.research_assumptions(sym, region="us", force_refresh=False, conn=conn)
            g = ((r.get("packet") or {}).get("growth") or {}).get("base")
            if g is not None:
                return float(g), "researcher_base"
        except Exception:
            pass
    h = _extract_historical(sym, conn, anchor_date=None) or {}
    return (h.get("rev_cagr_5y") or 0.0), "trailing_proxy"


def measure(sym, conn):
    row = {"sym": sym}
    rg, src = realistic_growth(sym, conn)
    row["realistic_g"] = round(rg, 4)
    row["src"] = src
    for name, (bb, ex, qw) in {"off": (False, False, False),
                               "on": (True, True, True)}.items():
        inv.XE_INVERSION_BUYBACK_ENABLED = bb
        inv.XE_INVERSION_EXIT_MULTIPLE_ENABLED = ex
        inv.XE_INVERSION_QUALITY_WACC_ENABLED = qw
        try:
            # apply_fix opts this call site into the channels (read-path behaviour);
            # the "off" condition passes False so it matches the sealed seat exactly.
            k = af.build_pit_kernel(sym, conn, ANCHOR or "2026-07-29",
                                    apply_fix=(name == "on"))
            if not k:
                row[name] = {"inv": False}
                continue
            bar, spot = k["implied_5y_cagr"], k["spot"]
            d = dict(k["market_drivers"])
            d["g0"] = rg
            val = inv.implied_price(d, k["ctx"])
            row[name] = {"bar": round(bar, 4), "bar_gap": round(rg - bar, 4),
                         "value_gap": round(val / spot - 1, 4) if spot else None}
        except Exception as e:
            row[name] = {"exc": str(e)[:60]}
    inv.XE_INVERSION_BUYBACK_ENABLED = False
    inv.XE_INVERSION_EXIT_MULTIPLE_ENABLED = False
    inv.XE_INVERSION_QUALITY_WACC_ENABLED = False
    return row


def main():
    out = []
    with get_engine().connect() as conn:
        for s in SYMS:
            out.append(measure(s, conn))
    print("JSON_START")
    print(json.dumps(out, default=str))
    print("JSON_END")

    valid = [r for r in out if isinstance(r.get("off"), dict) and "bar" in r["off"]
             and isinstance(r.get("on"), dict) and "bar" in r["on"]]
    print(f"\nMODE={MODE}  n_valid={len(valid)}")
    print("SYM    realistic src            | bar_OFF valGap_OFF | bar_ON valGap_ON")
    for r in valid:
        o, n = r["off"], r["on"]
        print(f"{r['sym']:6s} {r['realistic_g']*100:6.1f}%  {r['src']:14s} | "
              f"{o['bar']*100:6.1f}% {o['value_gap']*100:+7.1f}%  | "
              f"{n['bar']*100:6.1f}% {n['value_gap']*100:+7.1f}%")
    if valid:
        vg_off = [r["off"]["value_gap"] for r in valid if r["off"].get("value_gap") is not None]
        vg_on = [r["on"]["value_gap"] for r in valid if r["on"].get("value_gap") is not None]
        bear_off = sum(1 for x in vg_off if x < -0.15)
        bear_on = sum(1 for x in vg_on if x < -0.15)
        print(f"\nmean value_gap : OFF {st.mean(vg_off)*100:+.1f}%  ->  ON {st.mean(vg_on)*100:+.1f}%")
        print(f"'bearish' bucket (value_gap < -15%): OFF {bear_off}/{len(valid)}  ->  ON {bear_on}/{len(valid)}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Golden-symbol DCF regression harness for the institutional valuation v2 work.

Runs a cohort spanning institutional archetypes through the DCF kernel with ALL
v2 flags OFF vs ALL ON (explicit params → one process, no env needed) and diffs
intrinsic value + WACC + exit multiple + horizon + the ROIC flag. Also asserts
flag-on determinism (run twice → identical). Read-only.

    PYTHONPATH=/app python scripts/dcf_golden_regression.py
"""
from __future__ import annotations

from sqlalchemy import text

from app.db import get_engine
from app.engines.forward_model import (
    _extract_historical,
    _compute_wacc,
    _project_scenario,
    _load_symbol_assumptions,
)

# mega-cap net-cash, high-growth, levered utilities, net-cash+buybacks, cyclical, financial-bypass
COHORT = ["AAPL", "MSFT", "NVDA", "GOOGL", "SO", "DUK", "XOM", "JPM"]

OFF = dict(after_tax=False, rr=False, rs=False, gv2=False, mid=False, ntm=False, sx=False)
ON = dict(after_tax=True, rr=True, rs=True, gv2=True, mid=True, ntm=True, sx=True)


def _market_cap(sym, conn):
    r = conn.execute(text(
        "SELECT market_cap FROM screen_results WHERE symbol=:s ORDER BY run_ts DESC LIMIT 1"
    ), {"s": sym}).fetchone()
    return float(r[0]) if r and r[0] else 0.0


def _run(sym, conn, cfg):
    hist = _extract_historical(sym, conn)
    if not hist:
        return None
    cal = _load_symbol_assumptions(sym, region="us", conn=conn) or {}
    mc = _market_cap(sym, conn)
    w = _compute_wacc(sym, conn, mc, assumptions=cal, historical=hist, after_tax_wacc=cfg["after_tax"])
    base = _project_scenario(
        hist, "base", None, wacc=w["wacc"], assumptions=cal,
        reinvest_roic=cfg["rr"], reinvest_scale=cfg["rs"], growth_path_v2=cfg["gv2"],
        midyear=cfg["mid"], normalized_terminal_margin=cfg["ntm"], sector_exit_multiple=cfg["sx"],
    )
    return {
        "iv": base.get("implied_price"), "wacc": w["wacc"], "method": w.get("wacc_method"),
        "exit": base.get("exit_multiple_used"), "yrs": base.get("projection_years"),
        "roic_flag": (base.get("reinvestment_consistency") or {}).get("flag"),
    }


def main():
    eng = get_engine()
    conn = eng.connect()
    hdr = f"{'SYM':6}{'IV_off':>11}{'IV_on':>11}{'Δ%':>8}{'WACC_off':>10}{'WACC_on':>10}{'methodOn':>11}{'exitOn':>8}{'yrsOn':>6}  roic_flag / det"
    print(hdr)
    print("-" * len(hdr))
    try:
        for sym in COHORT:
            off = _run(sym, conn, OFF)
            on = _run(sym, conn, ON)
            if not off or not on:
                print(f"{sym:6}  (no historical data)")
                continue
            on2 = _run(sym, conn, ON)  # determinism check
            det = "OK" if (on2["iv"] == on["iv"]) else "FAIL"
            ivo, ivn = off["iv"] or 0.0, on["iv"] or 0.0
            d = ((ivn - ivo) / ivo * 100.0) if ivo else 0.0
            print(f"{sym:6}{ivo:>11.2f}{ivn:>11.2f}{d:>+7.1f}%{off['wacc']:>10.4f}{on['wacc']:>10.4f}"
                  f"{str(on['method']):>11}{str(on['exit']):>8}{str(on['yrs']):>6}  {on['roic_flag']} / det={det}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()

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
    net_debt = float(hist.get("total_debt") or 0) - float(hist.get("cash_and_equivalents") or 0)
    equity = base.get("intrinsic_value") or 0.0
    return {
        "iv": base.get("implied_price"), "wacc": w["wacc"], "method": w.get("wacc_method"),
        "exit": base.get("exit_multiple_used"), "yrs": base.get("projection_years"),
        "roic_flag": (base.get("reinvestment_consistency") or {}).get("flag"),
        "net_debt": net_debt, "equity": equity, "ev": equity + net_debt,
        "guard": bool(base.get("levered_equity_unstable")),
    }


def main():
    eng = get_engine()
    conn = eng.connect()
    B = 1e9
    hdr = (f"{'SYM':6}{'IV_off':>11}{'IV_on':>11}{'Δ%':>8}{'WACC_on':>9}{'methodOn':>11}"
           f"{'exitOn':>7}{'yrs':>4}{'nd/EV_on':>9}{'EV_on$B':>9}  roic_flag / det / guard")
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
            ndev = (on["net_debt"] / on["ev"]) if on["ev"] else 0.0
            guard = "GUARD" if on["guard"] else "-"
            print(f"{sym:6}{ivo:>11.2f}{ivn:>11.2f}{d:>+7.1f}%{on['wacc']:>9.4f}"
                  f"{str(on['method']):>11}{str(on['exit']):>7}{str(on['yrs']):>4}"
                  f"{ndev:>9.2f}{on['ev']/B:>9.1f}  {on['roic_flag']} / det={det} / {guard}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()

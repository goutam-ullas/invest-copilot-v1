"""Measure the SPAC trust-arb mechanism. REPRODUCIBLE re-run of `result-spac-trust-arb-v1.md`.

The v1 result was produced ad-hoc and could not be re-run, which is why it is being rebuilt here
rather than merely extended. Two things changed:

  * the share ticker now comes from `spac_tickers.resolve_share_tickers`, which VALIDATES each
    candidate against the SPAC's own IPO date instead of stripping a "U". The v1 derivation missed
    ~45% of names and, worse, silently read three unrelated companies' price histories (ROCC's
    series starts four years before its SPAC listed).
  * the risk-free leg reads `DGS2` from `macro_fred_series` and REFUSES to fall back to a constant.
    An earlier version of this measurement silently used a hardcoded 2% because `DGS1` does not
    exist in that table, and happened to produce the same answer -- which is exactly why a silent
    fallback is unacceptable here.

WHAT THIS IS NOT. Not a book and not a tradeable rule: the median day of year one is not an entry.
It measures whether the mechanism exists and survives costs.

    python scripts/measure_spac_trust_arb.py
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import statistics as st
import sys
from datetime import date, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

DEFAULT_DEADLINE_MONTHS = 24.0
TICK = 0.01                    # one cent on a ~$10 share
OBS_WINDOW_DAYS = 365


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


def _risk_free_curve(conn) -> dict:
    """DGS2 by date. RAISES if absent -- a silent constant fallback once hid a real defect."""
    from sqlalchemy import text
    rows = conn.execute(text(
        "SELECT date, value FROM macro_fred_series WHERE series_id='DGS2' "
        "AND value IS NOT NULL ORDER BY date")).fetchall()
    if not rows:
        raise SystemExit("DGS2 absent from macro_fred_series -- refusing to assume a constant rate")
    return {str(d)[:10]: float(v) / 100.0 for d, v in rows}


def _rate_at(curve: dict, keys: list, d: str) -> float | None:
    import bisect
    i = bisect.bisect_right(keys, d) - 1
    return curve[keys[i]] if i >= 0 else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start-year", type=int, default=None,
                    help="first IPO vintage to include (inclusive)")
    ap.add_argument("--end-year", type=int, default=None,
                    help="last IPO vintage to include (inclusive)")
    ap.add_argument("--as-of", default=None,
                    help="evaluation date; names whose 1-year window is not complete by this date "
                         "are EXCLUDED rather than measured on a partial window")
    args = ap.parse_args()

    # The 2019-2023 sample and the pre-registered 2024-2026 holdout live in the SAME table. Measuring
    # without a vintage filter would silently blend them and destroy the separation the holdout test
    # depends on, so the window is always stated in the output rather than assumed.
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()

    _ensure_env()
    from sqlalchemy import bindparam, text

    from app.db import get_engine
    from app.evals.spac_tickers import resolve_share_tickers

    with get_engine().connect() as c:
        rows = [dict(r._mapping) for r in c.execute(text(
            "SELECT symbol, company, ipo_date, trust_per_share, deadline_months "
            "FROM spac_trust_events WHERE symbol IS NOT NULL AND trust_per_share IS NOT NULL "
            "ORDER BY ipo_date")).fetchall()]
        # 21 unit tickers carry more than one 424B4 (amended or re-filed prospectuses). Keeping
        # both would count the same SPAC twice and quietly overweight whichever names re-filed.
        seen, events = set(), []
        n_vintage = n_truncated = 0
        for r in rows:
            k = str(r["symbol"] or "").upper()
            if k in seen:
                continue
            ipo_s = str(r["ipo_date"] or "")[:10]
            try:
                ipo = date.fromisoformat(ipo_s)
            except ValueError:
                continue
            if args.start_year and ipo.year < args.start_year:
                n_vintage += 1
                continue
            if args.end_year and ipo.year > args.end_year:
                n_vintage += 1
                continue
            # TRUNCATION. A SPAC that listed less than a year ago has no complete observation
            # window. Measuring it on a partial window would mix a 3-month read with a 12-month one
            # and bias toward whatever the market did most recently. Excluded, never extrapolated.
            if ipo + timedelta(days=OBS_WINDOW_DAYS) > as_of:
                n_truncated += 1
                continue
            seen.add(k)
            events.append(r)
        window = (f"{args.start_year or 'all'}-{args.end_year or 'all'}")
        print(f"filings={len(rows)}  vintage_window={window}  as_of={as_of}")
        print(f"  excluded: out_of_vintage={n_vintage}  incomplete_window={n_truncated}")
        print(f"  distinct SPACs in scope={len(events)}")
        if not events:
            raise SystemExit("no SPACs in the requested window")
        res = resolve_share_tickers(c, events)
        resolved = res["resolved"]
        print(f"events={res['stats']['events']}  resolved={res['stats']['resolved']}  "
              f"rejected={res['stats']['rejected']}")
        print(f"  rejection reasons: {json.dumps(res['stats']['reasons'])}", flush=True)

        curve = _risk_free_curve(c)
        ckeys = sorted(curve)

        tickers = sorted(set(resolved.values()))
        q = text("SELECT ticker, date, close, volume FROM sharadar_sep WHERE ticker IN :t "
                 "ORDER BY ticker, date").bindparams(bindparam("t", expanding=True))
        px: dict = {}
        for t, d, cl, vol in c.execute(q, {"t": tickers}).fetchall():
            if cl is not None and float(cl) > 0:
                px.setdefault(str(t).upper(), []).append(
                    (str(d)[:10], float(cl), float(vol or 0.0)))

    recs, dollar_vol = [], []
    for e in events:
        t = resolved.get(str(e["symbol"] or ""))
        if not t or t not in px:
            continue
        ipo = str(e["ipo_date"])[:10]
        end = str(date.fromisoformat(ipo) + timedelta(days=OBS_WINDOW_DAYS))
        win = [(d, cl, v) for d, cl, v in px[t] if ipo <= d <= end]
        if len(win) < 30:
            continue
        med_px = st.median([w[1] for w in win])
        dollar_vol.append(st.median([w[1] * w[2] for w in win]))
        trust = float(e["trust_per_share"])
        months = float(e["deadline_months"] or DEFAULT_DEADLINE_MONTHS)
        if not (6.0 <= months <= 36.0):
            months = DEFAULT_DEADLINE_MONTHS
        yrs = months / 12.0
        rf = _rate_at(curve, ckeys, ipo)
        if rf is None:
            continue
        # the trust earns the short rate until redemption; the holder receives the accreted value
        redeem = trust * (1.0 + rf) ** yrs
        ann = (redeem / med_px) ** (1.0 / yrs) - 1.0
        recs.append({"sym": e["symbol"], "tkr": t, "ipo": ipo, "yr": ipo[:4],
                     "px": med_px, "trust": trust, "rf": rf,
                     "ann": ann, "excess": ann - rf, "below": med_px < trust})

    n = len(recs)
    if not n:
        raise SystemExit("no measurable SPACs")
    exc = sorted(r["excess"] for r in recs)
    out = {
        "n": n,
        "pct_below_trust": round(sum(r["below"] for r in recs) / n, 4),
        "median_annualised": round(st.median([r["ann"] for r in recs]), 5),
        "median_risk_free": round(st.median([r["rf"] for r in recs]), 5),
        "median_excess": round(st.median(exc), 5),
        "pct_excess_positive": round(sum(x > 0 for x in exc) / n, 4),
        "by_vintage": {}, "costs": {}, "capacity": {},
    }
    # VINTAGE REWEIGHTING. Coverage is not uniform in time -- Sharadar carries the common share for
    # 2.6% of 2019 SPACs but 61% of 2021 ones, so the raw median is ~73% a single 2021 cohort. The
    # unresolved names are indistinguishable from the resolved ones on every observable term (trust
    # $10.00, 24 months, $200M raised), so the defensible correction is to reweight the per-vintage
    # medians by the TRUE vintage counts rather than the measured ones. Vintages with too few
    # measured names to carry a median are excluded and reported, not silently imputed.
    MIN_VINTAGE_N = 5
    true_counts: dict[str, int] = {}
    for e in events:
        y = str(e["ipo_date"])[:4]
        true_counts[y] = true_counts.get(y, 0) + 1
    num = den = 0.0
    unweighted = []
    for y in sorted({r["yr"] for r in recs}):
        g = [r["excess"] for r in recs if r["yr"] == y]
        m = st.median(g)
        out["by_vintage"][y] = {"n": len(g), "n_true": true_counts.get(y, 0),
                                "coverage": round(len(g) / max(true_counts.get(y, 1), 1), 3),
                                "median_excess": round(m, 5)}
        if len(g) >= MIN_VINTAGE_N:
            num += m * true_counts.get(y, 0)
            den += true_counts.get(y, 0)
        else:
            unweighted.append(y)
    out["vintage_reweighted_excess"] = round(num / den, 5) if den else None
    out["vintages_excluded_too_few"] = unweighted

    # COSTS. The exit is a REDEMPTION, not a sale -- one market transaction, amortised over the hold.
    med_yrs = st.median([float(e["deadline_months"] or DEFAULT_DEADLINE_MONTHS) / 12.0
                         for e in events])
    med_px_all = st.median([r["px"] for r in recs])
    for ticks in (1, 2, 5):
        half = ticks * TICK / 2.0 / med_px_all
        out["costs"][f"{ticks}_tick"] = {
            "annualised_cost": round(half / med_yrs, 5),
            "net_edge": round(out["median_excess"] - half / med_yrs, 5)}

    mdv = st.median(dollar_vol)
    out["capacity"] = {"median_daily_dollar_volume": round(mdv, 0)}
    for pct in (5, 10, 20):
        out["capacity"][f"book_at_{pct}pct_20d"] = round(mdv * pct / 100.0 * 20 * n / 1e6, 1)

    print("\n" + json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

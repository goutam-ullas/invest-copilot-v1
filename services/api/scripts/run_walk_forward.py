#!/usr/bin/env python3
"""Run the walk-forward backtest harness for the Expectations Engine.

Draws each (symbol, anchor) engine forecast from the existing PIT harness, scores
it out-of-sample (CRPS / pinball / interval score / coverage / direction / bias),
splits into train (< split-date, inspect-only) and test (>= split-date, reported),
and scores the as-of baselines (naive / momentum / consensus / analyst-panel) on
the same records.

Usage (from services/api, worker):
    PYTHONPATH=. python scripts/run_walk_forward.py
    PYTHONPATH=. python scripts/run_walk_forward.py --symbols=AAPL,MSFT --split-date=2018-01-01
    PYTHONPATH=. python scripts/run_walk_forward.py --anchors=2014-01-02,2019-01-02,2022-01-03
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")

from app.evals.walk_forward import run_walk_forward

# ~20-30 liquid large caps that live in market_price_daily deep history (2010+).
DEFAULT_UNIVERSE = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "JPM", "JNJ", "V", "PG",
    "HD", "KO", "PEP", "DIS", "CSCO", "INTC", "WMT", "XOM", "CVX", "MRK",
    "PFE", "T", "VZ", "MCD", "NKE", "ORCL", "IBM", "CAT", "GS", "UNH",
]

# Anchor grid spanning 2013-2024 so both train (<2016) and test (>=2016) folds
# populate AND a 365d horizon has fully elapsed (last anchor + 365d < today).
# One anchor near the start of each year (first trading day-ish).
DEFAULT_ANCHORS = [
    "2013-01-02", "2014-01-02", "2015-01-02", "2016-01-04", "2017-01-03",
    "2018-01-02", "2019-01-02", "2020-01-02", "2021-01-04", "2022-01-03",
    "2023-01-03", "2024-01-02",
]


def _fmt(x, pct: bool = False) -> str:
    if x is None:
        return "   —  "
    if pct:
        return f"{x * 100:6.1f}%"
    return f"{x:7.3f}"


def _print_fold(name: str, fold: dict) -> None:
    eng = fold.get("engine") or {}
    base = fold.get("baselines") or {}
    print(f"\n  [{name}]  n={fold.get('n')}")
    print(f"    ENGINE   crps={_fmt(eng.get('crps_mean'))}  "
          f"pinball={_fmt(eng.get('pinball_mean'))}  "
          f"cover={_fmt(eng.get('coverage'), pct=True)}  "
          f"dir={_fmt(eng.get('dir_hit'), pct=True)}  "
          f"bias={_fmt(eng.get('bias_pp'))}pp  "
          f"IS={_fmt(eng.get('interval_score_mean'))}")
    nb = base.get("naive") or {}
    mb = base.get("momentum") or {}
    cb = base.get("consensus") or {}
    ab = base.get("analyst_panel") or {}
    print(f"    naive    dir={_fmt(nb.get('dir_hit'), pct=True)}  "
          f"bias={_fmt(nb.get('bias_pp'))}pp  (n={nb.get('coverage_n')})")
    print(f"    momentum dir={_fmt(mb.get('dir_hit'), pct=True)}  "
          f"bias={_fmt(mb.get('bias_pp'))}pp  (n={mb.get('coverage_n')})")
    print(f"    consensus dir={_fmt(cb.get('dir_hit'), pct=True)}  "
          f"bias={_fmt(cb.get('bias_pp'))}pp  (n={cb.get('coverage_n')})")
    print(f"    analyst_panel engine_pctile={_fmt(ab.get('engine_percentile'))}  "
          f"(n={ab.get('coverage_n')})")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbols", default=None,
                    help="comma-separated tickers (default: 30 large caps)")
    ap.add_argument("--anchors", default=None,
                    help="comma-separated YYYY-MM-DD anchors (default: 2013-2024 grid)")
    ap.add_argument("--split-date", default="2016-01-01",
                    help="train (<) / test (>=) boundary (default 2016-01-01)")
    ap.add_argument("--region", default="us")
    ap.add_argument("--horizon-days", type=int, default=365)
    ap.add_argument("--json", action="store_true", help="dump the raw report as JSON")
    args = ap.parse_args()

    universe = ([s.strip().upper() for s in args.symbols.split(",") if s.strip()]
                if args.symbols else DEFAULT_UNIVERSE)
    anchors = ([a.strip() for a in args.anchors.split(",") if a.strip()]
               if args.anchors else DEFAULT_ANCHORS)

    pre_reg = {
        "hypothesis": ("Engine quantile forecasts score better out-of-sample "
                       "(lower CRPS/pinball, ~80% coverage, higher dir-hit) than "
                       "the naive/momentum/consensus baselines on the held-out "
                       "test fold."),
        "bar": ("TEST-fold engine CRPS <= momentum CRPS AND coverage in [0.70, "
                "0.90] AND dir-hit > naive dir-hit."),
    }

    print(f"walk-forward: {len(universe)} symbols x {len(anchors)} anchors "
          f"(split={args.split_date}, horizon={args.horizon_days}d)")
    report = run_walk_forward(
        universe=universe, anchors=anchors, region=args.region,
        horizon_days=args.horizon_days, split_date=args.split_date,
        pre_registration=pre_reg)

    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0

    print(f"\nrecords: {report['n_records']} kept / {report['n_attempted']} attempted "
          f"({report['n_skipped']} skipped)")
    if report.get("skip_reasons"):
        print("  skip reasons: " + ", ".join(
            f"{k}={v}" for k, v in sorted(report["skip_reasons"].items())))

    _print_fold("TRAIN (inspect-only)", report["folds"]["train"])
    _print_fold("TEST  (reported)", report["folds"]["test"])

    if report.get("by_regime"):
        print("\n  by regime:")
        for reg, fr in report["by_regime"].items():
            eng = fr.get("engine") or {}
            print(f"    {reg:>18}  n={fr.get('n')}  "
                  f"crps={_fmt(eng.get('crps_mean'))}  "
                  f"cover={_fmt(eng.get('coverage'), pct=True)}  "
                  f"dir={_fmt(eng.get('dir_hit'), pct=True)}")

    pr = report.get("pre_registration") or {}
    print(f"\n  pre-registration:")
    print(f"    hypothesis: {pr.get('hypothesis')}")
    print(f"    bar:        {pr.get('bar')}")
    print(f"\n  {report.get('dof_note')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

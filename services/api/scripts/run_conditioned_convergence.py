#!/usr/bin/env python3
"""Run the CONDITIONED-CONVERGENCE analysis off the feature cache.

Reads xe_backtest_features (populated once by
scripts/collect_backtest_features.py) and runs `run_conditioned_analysis` for:

    A  = unconditional            realized = k*gap
    B  = conditioned(price_mom)   realized = k0*gap + k1*(gap*price_mom_z)
    B  = conditioned(earn_surprise_mom)
    B  = conditioned(both)

Prints one table:  model | test MSE | test bias | test RANK-IC | coefs | n

THE HEADLINE: does ANY conditioned B beat the unconditional A on BOTH test MSE
(lower) AND test RANK-IC (higher), out-of-sample? If yes, conditioning the
fair-value→return convergence on forward signals recovers predictive power the
raw gap lacks. If no, the null stands even at a fair (regularized, three-way-
split, bigger-n) test.

ENGINE UNTOUCHED: analysis only; no engine path touched.

Usage (from services/api):
    PYTHONPATH=. python scripts/run_conditioned_convergence.py
    PYTHONPATH=. python scripts/run_conditioned_convergence.py --train-end=2018-01-01 --val-end=2021-01-01
    PYTHONPATH=. python scripts/run_conditioned_convergence.py --alphas=0,0.1,1,10,100
"""
from __future__ import annotations

import argparse
import json
import logging

logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")

from app.db import get_engine
from app.evals.conditioned_convergence import (
    run_conditioned_analysis, load_features)


def _fmt(x, digits: int = 5) -> str:
    if x is None:
        return "    —   "
    return f"{x:+.{digits}f}"


def _fmt_coefs(coefs) -> str:
    if not coefs:
        return "—"
    return "  ".join(f"{k}={v:+.4f}" for k, v in coefs.items())


def _row(label: str, model: dict) -> str:
    return (f"  {label:26s} "
            f"MSE={_fmt(model.get('mse')):>10s}  "
            f"bias={_fmt(model.get('bias')):>10s}  "
            f"rankIC={_fmt(model.get('rank_ic'), 3):>8s}  "
            f"n={str(model.get('n')):>4s}   "
            f"{_fmt_coefs(model.get('coefs'))}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--region", default="us")
    ap.add_argument("--train-end", default="2018-01-01")
    ap.add_argument("--val-end", default="2021-01-01")
    ap.add_argument("--alphas", default=None,
                    help="comma-separated ridge alphas "
                         "(default 0,0.01,0.1,0.3,1,3,10,30,100)")
    ap.add_argument("--json", action="store_true",
                    help="dump raw report dicts as JSON")
    args = ap.parse_args()

    alphas = ([float(a) for a in args.alphas.split(",") if a.strip()]
              if args.alphas else None)

    eng = get_engine()
    with eng.connect() as conn:
        feats = load_features(conn, region=args.region)
        if not feats:
            print("No rows in xe_backtest_features. Run "
                  "scripts/collect_backtest_features.py first.")
            return 1

        n_pm = sum(1 for r in feats if r.get("price_mom") is not None)
        n_em = sum(1 for r in feats if r.get("earn_surprise_mom") is not None)
        print(f"loaded {len(feats)} cached feature rows "
              f"(price_mom present: {n_pm}, earn_surprise_mom present: {n_em})")
        print(f"split: TRAIN < {args.train_end} <= VAL < {args.val_end} <= TEST\n")

        configs = [
            ("A (unconditional)", None),
            ("B (price_mom)", ["price_mom"]),
            ("B (earn_surprise_mom)", ["earn_surprise_mom"]),
            ("B (both)", ["price_mom", "earn_surprise_mom"]),
        ]

        reports = {}
        # Run the A model once (it is identical across configs); reuse via the
        # first analysis, then run each B config.
        base_rep = run_conditioned_analysis(
            conn, region=args.region, signals=["price_mom"],
            train_end=args.train_end, val_end=args.val_end, alphas=alphas)
        model_a = base_rep.get("model_A") or {}
        fold_sizes = base_rep.get("fold_sizes") or {}
        baseline = base_rep.get("baseline_center_on_spot") or {}

        print(f"fold sizes: train={fold_sizes.get('train')} "
              f"val={fold_sizes.get('val')} test={fold_sizes.get('test')}\n")

        print("=== TEST-FOLD METRICS (lower MSE better; higher RANK-IC better) ===")
        print(_row("center_on_spot (pred 0)", baseline))
        print(_row("A (unconditional)", model_a))

        for label, sigs in configs:
            if sigs is None:
                continue
            rep = run_conditioned_analysis(
                conn, region=args.region, signals=sigs,
                train_end=args.train_end, val_end=args.val_end, alphas=alphas)
            reports[label] = rep
            b = rep.get("model_B") or {}
            b = dict(b)
            b_alpha = b.get("selected_alpha")
            print(_row(f"{label} α={b_alpha}", b))

        print("\n=== HEADLINE: does any B beat A on BOTH test MSE AND test RANK-IC? ===")
        any_both = False
        for label, sigs in configs:
            if sigs is None:
                continue
            hl = (reports.get(label) or {}).get("headline") or {}
            both = hl.get("b_beats_a_both")
            any_both = any_both or bool(both)
            print(f"  {label:26s} beats_MSE={hl.get('b_beats_a_mse')!s:5s}  "
                  f"beats_rankIC={hl.get('b_beats_a_rank_ic')!s:5s}  "
                  f"BOTH={hl.get('b_beats_a_both')!s:5s}  "
                  f"(Δmse={_fmt(hl.get('delta_mse'))}, "
                  f"ΔrankIC={_fmt(hl.get('delta_rank_ic'), 3)})")
        print(f"\n  >>> ANY conditioned model beats A on BOTH metrics OOS: "
              f"{'YES' if any_both else 'NO'}")

        if args.json:
            print("\n=== RAW JSON ===")
            print(json.dumps({"model_A": model_a, "baseline": baseline,
                              "fold_sizes": fold_sizes,
                              "B": {k: v for k, v in reports.items()}},
                             indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

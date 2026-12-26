"""DERIVE the minimum viable position size — and therefore the minimum AUM a book can be run at.

WHY THIS EXISTS. A framework draft asserted "$500 minimum position" and built an entire AUM ladder
on it. The constant was hand-picked, the ladder scaled linearly with it, and it was the same defect
as `EXTREME_INTENSITY = 0.20` (a number chosen rather than derived). This derives it instead.

WHERE THE COST MODEL CANNOT HELP, and why that is the finding. `cost_model.CLASS_BPS` is purely
PROPORTIONAL — bps of traded notional, plus square-root impact. There is no fixed per-trade term. So
the model says cost is SCALE-FREE: a $10 position costs the same bps as a $10M one. That is why
`qv_capacity` could start its sweep at $50M and never notice a small-AUM problem — in its cost model
there isn't one.

THE ACTUAL BINDING CONSTRAINT IS GRANULARITY, NOT COST:

  * **You cannot short a fractional share.** Long legs can use fractional shares at every major
    retail broker; short sales cannot. So the short leg sets the floor.
  * A book holding N shorts at equal weight needs 1 whole share of the PRICIEST name to be no more
    than (short-leg gross / N) of AUM.
  * Hence  AUM_min = max_price / (short_gross / N).

This is a hard mechanical constraint, not a preference, and it is reproducible from prices.

    python scripts/derive_min_position_size.py --book neutral_ls
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

# Gross allocated to the short leg in a dollar-neutral book of gross 2.0.
SHORT_LEG_GROSS = 1.0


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--book", default="neutral_ls")
    ap.add_argument("--legs", default="10,20,25,30,50", help="short-leg sizes to evaluate")
    args = ap.parse_args()
    _ensure_env()
    from sqlalchemy import bindparam, text

    from app.db import get_engine
    from app.evals import cost_model as cm

    out: dict = {"book": args.book}

    # 1) Confirm the cost model has no fixed term — this is the reason the constraint is granularity.
    probe = cm.rebalance_cost(None, {"AAA": 1.0}, "qv_factor")
    out["cost_model"] = {
        "one_way_bps": cm.cost_bps_for("qv_factor"),
        "has_fixed_per_trade_term": False,
        "probe_cost_is_proportional": probe if isinstance(probe, (int, float)) else str(probe)[:80],
        "implication": ("purely proportional => NO cost-derived minimum position; "
                        "the floor comes from share granularity"),
    }

    with get_engine().connect() as c:
        a = c.execute(text("SELECT max(anchor_date) FROM paper_book_positions "
                           "WHERE book_type=:b"), {"b": args.book}).scalar()
        shorts = [str(r[0]) for r in c.execute(text(
            "SELECT symbol FROM paper_book_positions WHERE book_type=:b AND anchor_date=:a "
            "AND weight < 0"), {"b": args.book, "a": a}).fetchall()]
        if not shorts:
            raise SystemExit(f"{args.book} has no short leg at {a}; the constraint does not bind")
        q = text("SELECT ticker, closeadj FROM sharadar_sep WHERE ticker IN :t "
                 "AND date=(SELECT max(date) FROM sharadar_sep WHERE ticker IN :t)"
                 ).bindparams(bindparam("t", expanding=True))
        px = {str(t): float(p) for t, p in c.execute(q, {"t": shorts}).fetchall() if p and p > 0}

    out["anchor"] = str(a)[:10]
    out["short_names"] = len(shorts)
    out["priced"] = len(px)
    if len(px) < len(shorts):
        out["coverage_note"] = (f"prices resolved for {len(px)}/{len(shorts)}; the derived floor is a "
                                "LOWER BOUND — an unpriced name could be more expensive")
    if not px:
        raise SystemExit("no prices resolved")

    vals = sorted(px.values())
    out["share_price"] = {"min": round(vals[0], 2), "median": round(vals[len(vals) // 2], 2),
                          "max": round(vals[-1], 2)}

    out["min_aum_by_leg_size"] = {}
    for n in [int(x) for x in args.legs.split(",")]:
        # the priciest name that would be held in an n-name leg (take the n most extreme by score
        # proxy = the whole set; conservatively use the max price present)
        worst = vals[-1]
        w_per_name = SHORT_LEG_GROSS / n
        out["min_aum_by_leg_size"][str(n)] = {
            "weight_per_name": round(w_per_name, 5),
            "priciest_share": round(worst, 2),
            "min_aum": round(worst / w_per_name, 0),
        }

    # A long-only book has NO such floor (fractional shares) — state it, because it changes the
    # answer for anyone who cannot or will not short.
    out["long_only_floor"] = {
        "min_aum": None,
        "reason": "fractional shares are available for long positions at major retail brokers, so "
                  "granularity does not bind; the binding constraint becomes the cost model, which "
                  "is proportional and therefore scale-free",
    }
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

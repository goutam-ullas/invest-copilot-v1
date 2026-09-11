#!/usr/bin/env python
"""Seed a permanent reviewer account for the connector submissions.

The directories want a fully populated account a reviewer can use end to
end. The demo session is ephemeral and expires; this seeds a real,
long-lived account instead. The login itself is created by a person in
the Supabase dashboard (Authentication -> Users -> Add user) and signed
in once, so that an `app_users` row exists; this script then gives it:

  * the demo portfolio (the same seeded book the demo uses),
  * a read on every name that has a driver structure,
  * one recorded view with a structured revisit trigger,

and prints what it did. Idempotent: re-running refreshes the reads and
adds nothing twice.

    DEMO_MODE_ENABLED=1 PYTHONPATH=. python scripts/seed_reviewer_account.py --email contact@example.com
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import text

from app.db import get_engine


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--template", default="tech_heavy")
    ap.add_argument("--no-reads", action="store_true")
    args = ap.parse_args()

    eng = get_engine()
    with eng.connect() as conn:
        row = conn.execute(text("SELECT id FROM app_users WHERE lower(email) = lower(:e)"), {"e": args.email}).fetchone()
    if not row:
        print(f"no app_users row for {args.email}: create the login in Supabase and sign in once, then re-run", file=sys.stderr)
        return 2
    user_id = str(row[0])
    print("user", user_id)

    from app.engines.demo_seeder import seed_demo_portfolio
    seeded = seed_demo_portfolio(user_id, template=args.template)
    print("portfolio", {k: seeded.get(k) for k in ("ok", "skipped", "reason", "positions", "error") if k in seeded})
    if not seeded.get("ok") or seeded.get("skipped"):
        print("set DEMO_MODE_ENABLED=1 for the seeder", file=sys.stderr)
        return 3

    with eng.connect() as conn:
        symbols = [r[0] for r in conn.execute(text("SELECT DISTINCT symbol FROM portfolio_positions WHERE user_id = :u"), {"u": user_id}).fetchall()]
    print("holdings", symbols)

    if not args.no_reads:
        from app.engines.drivers.consultation import consult
        reads = {}
        for sym in symbols:
            try:
                out = consult(sym, "us", user_id=user_id)
                reads[sym] = "ok" if out.get("ok") else (out.get("reason") or "no read")
            except Exception as e:
                reads[sym] = f"error: {str(e)[:60]}"
        print("reads", reads)

    from app.engines.examined_conviction import record_examined_conviction
    with eng.connect() as conn:
        have = conn.execute(text("SELECT count(*) FROM examined_conviction WHERE user_id = :u"), {"u": user_id}).scalar() or 0
    if have == 0 and "NVDA" in symbols:
        rec = record_examined_conviction(
            user_id, "NVDA", stance_action="hold",
            reason="Reviewer account: holding while the data-center print stays above what the price needs.",
            revisit_condition="Revisit if the next data-center print comes in under 24%.",
            revisit_driver_id="data_center_revenue_growth", revisit_metric="driver:data_center_revenue_growth",
            revisit_comparator="<", revisit_threshold=0.24, revisit_unit="pct",
            trigger_provenance="pull", source_artifact="reviewer_seed", region="us")
        print("view", rec)
    else:
        print("view", f"{have} already recorded")
    return 0


if __name__ == "__main__":
    sys.exit(main())

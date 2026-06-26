#!/usr/bin/env python3
"""
acc_funnel_read.py — the concierge-test measurement harness (30-day MVP, M3).

Read-only. Computes the activation funnel + conviction-quality + coverage (ACC)
for a cohort, so the M4 concierge test can be scored against the kill criterion:

    < ~20-25% of activated users complete one examined conviction  ->  STOP
    (do not build the Phase-1 notification/Today routing; pivot to weekly companion)

Server-side we can measure connected -> authored-a-conviction (the bar). The
"saw the prompt -> authored" completion rate needs the PostHog funnel
(examination_opened -> examination_committed) and is noted, not computed here.

Run on the Fly machine against prod:
    fly ssh console -a api-morning-silence-6501 \
      -C "/bin/sh -lc 'cd /app && PYTHONPATH=. python3 scripts/acc_funnel_read.py'"

Or pipe it over stdin (no deploy needed):
    fly ssh console -a api-morning-silence-6501 \
      -C "/bin/sh -lc 'cd /app && PYTHONPATH=. python3 -'" < scripts/acc_funnel_read.py

Flags:
    --since YYYY-MM-DD   scope convictions to created_at >= this (the test cohort)
    --exclude-demo       drop user_ids that look like demo/ephemeral sessions
"""
from __future__ import annotations

import argparse
import statistics
import sys

from sqlalchemy import text

from app.db import get_engine


def _median(vals: list) -> float | None:
    vals = [v for v in vals if v is not None]
    return round(statistics.median(vals), 2) if vals else None


def _mean(vals: list) -> float | None:
    vals = [v for v in vals if v is not None]
    return round(statistics.fmean(vals), 2) if vals else None


def _pct(num: int, den: int) -> str:
    if not den:
        return "  n/a (0 denom)"
    return f"{100.0 * num / den:5.1f}%  ({num}/{den})"


def _is_demoish(uid: str) -> bool:
    u = (uid or "").lower()
    return ("demo" in u) or u.startswith("anon") or ("ephemeral" in u)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default=None, help="ISO date 'YYYY-MM-DD' — scope convictions to created_at >= this")
    ap.add_argument("--exclude-demo", action="store_true", help="drop demo/ephemeral-looking user_ids")
    args = ap.parse_args()

    eng = get_engine()
    with eng.connect() as conn:
        # ---- activation: who has a connected portfolio (held positions) ----
        connected_rows = conn.execute(text(
            "SELECT DISTINCT user_id FROM portfolio_positions WHERE user_id IS NOT NULL"
        )).fetchall()
        connected = {r[0] for r in connected_rows}

        # ---- the authored convictions (optionally scoped to the cohort window) ----
        where = ""
        params: dict = {}
        if args.since:
            where = "WHERE created_at >= :since"
            params["since"] = args.since
        conv_rows = conn.execute(text(f"""
            SELECT user_id, stance_action, trigger_provenance, reason,
                   grounded_signals, resolved_outcome
            FROM examined_conviction {where}
        """), params).fetchall()

        # ---- latest ACC snapshot per user ----
        acc_rows = conn.execute(text("""
            SELECT user_id, snapshot_date, acc_weight_pct, acc_count_pct,
                   held_positions, examined_positions
            FROM acc_daily
            ORDER BY user_id, snapshot_date DESC
        """)).fetchall()

    if args.exclude_demo:
        connected = {u for u in connected if not _is_demoish(u)}
        conv_rows = [r for r in conv_rows if not _is_demoish(r[0])]
        acc_rows = [r for r in acc_rows if not _is_demoish(r[0])]

    # ---- conviction quality ----
    authored_users = {r[0] for r in conv_rows}
    total_conv = len(conv_rows)
    by_action: dict[str, int] = {}
    by_prov: dict[str, int] = {}
    for r in conv_rows:
        by_action[r[1] or "?"] = by_action.get(r[1] or "?", 0) + 1
        by_prov[r[2] or "?"] = by_prov.get(r[2] or "?", 0) + 1
    price_triggered = sum(1 for r in conv_rows if (r[2] or "") == "price")
    price_justified = sum(1 for r in conv_rows if (r[2] or "") == "price" and (r[1] or "") in ("hold", "add"))
    reason_lens = [len((r[3] or "").split()) for r in conv_rows]            # words = grounding-depth proxy
    grounded = [r[4] for r in conv_rows]
    resolved = sum(1 for r in conv_rows if r[5])

    # ---- latest ACC per user (rows already sorted DESC by snapshot_date) ----
    latest: dict[str, tuple] = {}
    for r in acc_rows:
        if r[0] not in latest:
            latest[r[0]] = r
    acc_w = [r[2] for r in latest.values()]
    acc_c = [r[3] for r in latest.values()]
    open_q = [(r[4] or 0) - (r[5] or 0) for r in latest.values()]
    acc_ge_60 = sum(1 for v in acc_w if v is not None and v >= 60.0)

    # ---- the report ----
    scope = f"since {args.since}" if args.since else "all time"
    demo = " (demo excluded)" if args.exclude_demo else ""
    print("=" * 64)
    print(f"  ACC CONCIERGE FUNNEL — {scope}{demo}")
    print("=" * 64)

    print("\n  ACTIVATION (the kill-criterion bar)")
    print(f"    connected users (held a portfolio) : {len(connected)}")
    print(f"    users who authored >=1 conviction  : {len(authored_users)}")
    print(f"    first-conviction rate              : {_pct(len(authored_users & connected), len(connected))}")
    print(f"      KILL if < ~20-25%  ->  pivot to the weekly companion")
    print(f"    (saw-prompt -> completed rate: PostHog examination_opened->committed, not server-side)")

    print("\n  CONVICTION QUALITY")
    print(f"    total convictions authored         : {total_conv}")
    print(f"    by stance_action                   : {dict(sorted(by_action.items()))}")
    print(f"    by trigger_provenance              : {dict(sorted(by_prov.items()))}")
    print(f"    median grounding depth (words)     : {_median(reason_lens)}")
    print(f"    avg grounded_signals seen          : {_mean(grounded)}")
    print(f"    price-triggered share (brake A)    : {_pct(price_triggered, total_conv)}")
    print(f"      ...of which justified hold/add   : {_pct(price_justified, price_triggered)}")
    print(f"    resolved convictions               : {resolved}")

    print("\n  COVERAGE — ACC (depth; reads ~0 until the write-path fills)")
    print(f"    users with an ACC snapshot         : {len(latest)}")
    print(f"    mean / median ACC (weight %)       : {_mean(acc_w)} / {_median(acc_w)}")
    print(f"    mean / median ACC (count %)        : {_mean(acc_c)} / {_median(acc_c)}")
    print(f"    users with ACC >= 60%              : {acc_ge_60}")
    print(f"    avg open questions per user        : {_mean(open_q)}")
    print("=" * 64)
    return 0


if __name__ == "__main__":
    sys.exit(main())

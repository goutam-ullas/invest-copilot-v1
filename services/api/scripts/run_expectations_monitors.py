#!/usr/bin/env python3
"""Run the Expectations Engine integrity MONITORS (Phase 5, PR-5.3) manually.

The four guards over the ship-dark engine ledger:
  - anchor alarm       — |p50 − spot| distribution + systematic-bias detection
  - entropy floor      — collapsed-distribution / pinned-p_exceed detection
  - coverage autopilot — realized P10-P90 coverage vs the 75-85% target
  - seat calibration   — per-seat process (abstention/|notch|/outlier) NOW +
                         outcome reliability/Brier (dormant until 365d resolves)

Read-only by default (does NOT persist a snapshot or adjust widen_mult) so it is
safe to run on the worker any time to eyeball engine health. Flags:

  --persist        write a snapshot per monitor into expectations_monitor_runs
  --lookback=14    days of published distributions to include (default 14)
  --region=us

The nightly cron (job_expectations_monitors, gated by XE_MONITORS_ENABLED)
persists + logs alerts; this script is the on-demand equivalent for the worker,
matching the pre-launch "scheduler is OFF" posture where scheduled work runs via
manual worker-side invocation.
"""
from __future__ import annotations

import json
import logging
import sys

logging.basicConfig(level=logging.ERROR, format="%(name)s: %(message)s")

from app.engines.expectations.expectations_monitors import run_all_monitors  # noqa: E402


def main() -> int:
    persist = False
    lookback = 14
    region = "us"
    for arg in sys.argv[1:]:
        if arg == "--persist":
            persist = True
        elif arg.startswith("--lookback="):
            try:
                lookback = max(1, int(arg.split("=", 1)[1]))
            except ValueError:
                pass
        elif arg.startswith("--region="):
            region = arg.split("=", 1)[1].strip()
        elif arg in ("-h", "--help"):
            print(__doc__)
            return 0

    result = run_all_monitors(region=region, lookback_days=lookback, persist=persist)
    if not result.get("ok"):
        print(f"MONITORS FAILED: {result.get('error')}")
        return 1

    for name, rep in (result.get("monitors") or {}).items():
        flag = "🚨 ALERT" if rep.get("alert") else "ok"
        n = rep.get("n", rep.get("n_resolved"))
        print(f"\n── {name} [{flag}]  (n={n})")
        for reason in (rep.get("alert_reasons") or []):
            print(f"   ⚠️  {reason}")
        # compact metric echo (drop verbose per-symbol / per-seat blocks)
        metrics = {k: v for k, v in rep.items() if k not in (
            "ok", "monitor", "alert", "alert_reasons", "thresholds", "region",
            "collapsed_symbols", "pinned_symbols", "extreme_symbols", "per_seat")}
        print("   " + json.dumps(metrics, default=str))
        # seat_calibration: one compact line per seat
        for sid, entry in (rep.get("per_seat") or {}).items():
            print(f"     · {sid}: " + json.dumps(entry, default=str))

    print(f"\nsnapshots_written={result.get('snapshots_written')} "
          f"n_alerts={result.get('n_alerts')} persist={result.get('persist')}")
    # Exit non-zero when any monitor alerts so a caller/cron wrapper can react.
    return 2 if result.get("n_alerts") else 0


if __name__ == "__main__":
    raise SystemExit(main())

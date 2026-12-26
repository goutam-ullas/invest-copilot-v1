"""Run the `ftd_pod` admission gate ONCE, per `prereg-ftd-pod-admission-v1.md`.

Applies the REGISTERED criterion, not the implemented one. `ftd_pod.backtest` computes H1/H2 but its
`admit` flag checks only the full-period Sharpe:

    admit = corr_book <= 0.30 and trad_sh > 0.20          # both halves never checked

The registration requires Sharpe > 0.20 in BOTH OOS halves, so a pod could otherwise be admitted on
one strong half. That is the third guard in this pod found weaker than its own description.

Also runs the PIT widen-the-skip test the docstring commits to: re-measure at larger LAG_MONTHS. If
the edge dies as the skip widens, the signal was leaning on the SEC publish lag — i.e. lookahead.

One run, one verdict. On failure nothing is re-derived.

    python scripts/run_ftd_admission_gate.py
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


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
    _ensure_env()
    from app.evals import ftd_pod as fp
    from app.db import get_engine

    out = {"extreme_intensity": fp.EXTREME_INTENSITY, "lag_months": fp.LAG_MONTHS}
    print(f"EXTREME_INTENSITY={fp.EXTREME_INTENSITY} (Reg-SHO derived)", flush=True)

    bt = fp.backtest()
    out["backtest"] = {k: bt.get(k) for k in
                       ("tradable", "with_untradable_tail", "long_leg", "short_leg",
                        "corr_to_book", "corr_to_spy", "admit")}

    trad = bt.get("tradable") or {}
    sh, h1, h2 = trad.get("sharpe"), trad.get("H1"), trad.get("H2")
    corr = bt.get("corr_to_book")

    # ---- the REGISTERED gate -----------------------------------------------------------------
    checks = {
        "corr_to_book_le_0.30": (corr is not None and corr <= 0.30),
        "full_sharpe_gt_0.20": (sh is not None and sh > 0.20),
        "H1_sharpe_gt_0.20": (h1 is not None and h1 > 0.20),
        "H2_sharpe_gt_0.20": (h2 is not None and h2 > 0.20),
    }
    # The guard must actually exclude, or the "tradable" book is not tradable-tested at all.
    full_sh = (bt.get("with_untradable_tail") or {}).get("sharpe")
    checks["guard_is_active"] = (full_sh is not None and sh is not None and full_sh != sh)
    # Leg attribution: the docstring's own mirage test.
    lsh = (bt.get("long_leg") or {}).get("sharpe")
    ssh = (bt.get("short_leg") or {}).get("sharpe")
    checks["edge_not_only_untradable_short_leg"] = (lsh is not None and lsh > 0)
    out["legs"] = {"long_sharpe": lsh, "short_sharpe": ssh}

    # ---- PIT widen-the-skip --------------------------------------------------------------------
    pit = {}
    orig = fp.LAG_MONTHS
    try:
        for lag in (orig, orig + 1, orig + 2, orig + 4):
            fp.LAG_MONTHS = lag
            with get_engine().connect() as conn:
                ftd, adv, ret, shv = fp._load(conn)
            s = fp._series(ftd, adv, ret, shv, exclude_extreme=True)
            v = [s[m] for m in sorted(s)]
            if len(v) >= 12:
                mu, sd = sum(v) / len(v), fp._std(v)
                pit[f"lag_{lag}"] = round((mu * 12) / (sd * (12 ** 0.5)), 3) if sd else None
            else:
                pit[f"lag_{lag}"] = None
    finally:
        fp.LAG_MONTHS = orig
    out["pit_widen_skip"] = pit
    base = pit.get(f"lag_{orig}")
    wide = [v for k, v in pit.items() if k != f"lag_{orig}" and v is not None]
    # If the edge collapses as the skip widens, it was leaning on the publish lag.
    checks["pit_survives_wider_skip"] = bool(
        base is not None and wide and max(wide) >= 0.5 * base) if (base or 0) > 0 else False

    out["checks"] = checks
    out["ADMIT"] = all(checks.values())
    out["verdict"] = ("ADMITTED — clears every registered criterion" if out["ADMIT"] else
                      "NOT ADMITTED — failed: " + ", ".join(k for k, v in checks.items() if not v))
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

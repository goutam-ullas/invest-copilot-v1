"""Monthly forward-ledger + paper-book accrual (the A1 prop-book cadence).

One command that grows the live track record by one anchor:
  1. persist a fresh ensemble snapshot for each arm (gpt-4o v1 + Claude-Opus frontier) — GATED LLM spend,
  2. settle any signal anchors that have matured to the 365d horizon (free),
  3. construct + persist the paper book for each arm x {ls, long_only} from the just-written components (free),
  4. settle any book positions that have matured (free).

Leak-proof by construction: the 365d return is unrealized at seal time. NEVER places a trade or moves money.

Run via the cost-guarded wrapper `scripts/monthly_forward_book_run.sh --go` (which is what enforces the spend
gate). Direct invocation is for the scheduled task / manual pilots:

    python scripts/run_monthly_forward_book.py --smoke               # ~4 names, ~$1, validates the pipeline
    python scripts/run_monthly_forward_book.py --max-names 320        # ~150 persisted, ~$40 both arms
    python scripts/run_monthly_forward_book.py --arms gpt4o --max-names 320   # cheap arm only (~$8)
"""
from __future__ import annotations

import argparse
import json
import os


def _ensure_env() -> None:
    """Load NEON/API keys from a repo .env ONLY if not already set — MUST run before importing app.core.config
    (settings caches NEON_CONN_STR at class-definition time). No-op on Fly / a configured shell."""
    if os.getenv("NEON_CONN_STR"):
        return
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    for p in ("${PROJECT_ROOT}",
              os.path.expanduser("~/Developer/invest-copilot-v1/services/.env")):
        if os.path.exists(p):
            load_dotenv(p)
            if os.getenv("NEON_CONN_STR"):
                return


def main() -> None:
    ap = argparse.ArgumentParser(description="Monthly forward-ledger + paper-book accrual.")
    ap.add_argument("--max-names", type=int, default=320,
                    help="candidate cap per snapshot (~45-50%% persist after invertibility/evidence filters; "
                         "320 targets ~150 persisted)")
    ap.add_argument("--smoke", action="store_true", help="tiny validation run (~4 names, ~$1)")
    ap.add_argument("--arms", default="both", choices=["both", "gpt4o", "opus"])
    args = ap.parse_args()

    _ensure_env()
    from app.evals import forward_ledger as fl

    max_names = 4 if args.smoke else args.max_names
    arms = []
    if args.arms in ("both", "gpt4o"):
        arms.append(("openai/gpt-4o", fl.LEDGER_MODEL_VERSION))
    if args.arms in ("both", "opus"):
        arms.append(("claude-opus-4-8", fl.FRONTIER_LEDGER_MODEL_VERSION))

    out: dict = {"max_names": max_names, "smoke": args.smoke, "snapshots": [], "books": []}

    for rm, mv in arms:
        r = fl.persist_forward_snapshot(max_names=max_names, reasoning_model=rm, model_version=mv)
        rec = {"arm": mv, "reasoning_model": rm,
               **{k: r.get(k) for k in ("ok", "anchor", "attempted", "persisted", "error")}}
        out["snapshots"].append(rec)
        print("SNAPSHOT " + json.dumps(rec, default=str), flush=True)

    out["settle"] = fl.settle()
    print("SETTLE " + json.dumps(out["settle"], default=str), flush=True)

    # Construct + persist the FUND SUITE for every arm (free — reconstructs from the just-written components).
    from app.evals import fund_specs as fs
    from app.evals import combined_book as cb
    for rm, mv in arms:
        for spec in fs.FUNDS:
            b = fl.persist_fund_snapshot(model_version=mv, spec=spec)
            rec = {"arm": mv, "fund": spec.label,
                   **{k: b.get(k) for k in ("ok", "anchor", "n_positions", "error")}}
            out["books"].append(rec)
            print("BOOK " + json.dumps(rec, default=str), flush=True)
        # the multi-strat capstone — equal-capital pod aggregation (sealed like the funds, its own live track).
        cbk = cb.persist_combined_book(model_version=mv, pods=cb.DEFAULT_PODS)
        rec = {"arm": mv, "fund": "combined",
               **{k: cbk.get(k) for k in ("ok", "anchor", "n_positions", "error")}}
        out["books"].append(rec)
        print("BOOK " + json.dumps(rec, default=str), flush=True)

    # DETERMINISTIC pods (arm-independent, own model_version) — persist ONCE, settled at their own horizon.
    from app.evals import event_pod as evp
    from app.evals import rotation_pod as rp
    ev = evp.persist_event_book()
    out["books"].append({"arm": evp.EVENT_POD_MODEL_VERSION, "fund": "event_pead",
                         **{k: ev.get(k) for k in ("ok", "anchor", "n_positions", "error")}})
    print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)
    ro = rp.persist_rotation_book()
    out["books"].append({"arm": rp.ROTATION_MODEL_VERSION, "fund": "macro_rotation",
                         **{k: ro.get(k) for k in ("ok", "anchor", "n_positions", "flat", "error")}})
    print("BOOK " + json.dumps(out["books"][-1], default=str), flush=True)

    out["settle_book"] = fl.settle_book()   # LLM books settle at 365d
    print("SETTLE_BOOK " + json.dumps(out["settle_book"], default=str), flush=True)
    # the deterministic pods settle at their OWN horizons (PEAD ~90d, rotation ~90d), NOT 365d.
    out["settle_event"] = fl.settle_book(horizon=evp.EVENT_POD_HORIZON_DAYS,
                                         model_version=evp.EVENT_POD_MODEL_VERSION)
    out["settle_rotation"] = fl.settle_book(horizon=rp.ROTATION_HORIZON_DAYS,
                                            model_version=rp.ROTATION_MODEL_VERSION)
    print("SETTLE_PODS " + json.dumps({"event": out["settle_event"], "rotation": out["settle_rotation"]},
                                      default=str), flush=True)

    persisted = sum(int(s.get("persisted") or 0) for s in out["snapshots"])
    books_ok = sum(1 for b in out["books"] if b.get("ok"))
    print("SUMMARY " + json.dumps({
        "arms": [s["arm"] for s in out["snapshots"]],
        "names_persisted_total": persisted,
        "books_persisted": books_ok,
        "signal_settled": (out["settle"] or {}).get("horizon"),
        "book_settled": (out["settle_book"] or {}).get("settled"),
    }, default=str), flush=True)


if __name__ == "__main__":
    main()

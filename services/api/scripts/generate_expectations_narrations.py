"""BACKFILL the expectations-narration cache for symbols analysed before the
narration became part of the pipeline.

This is NOT the normal path. `run_lead_analyst` generates a narration as part of
every analysis, scheduled or user-triggered, because a symbol that has been
analysed but not narrated is half-analysed and nothing in the system knows it.
This script exists for the back catalogue and for one-off repair.

Keyed by card_id, so re-running is free for symbols whose price, kernel and
cohort snapshot are unchanged, and automatically refreshes the ones that moved.

    PYTHONPATH=. python scripts/generate_expectations_narrations.py AVGO KO
    PYTHONPATH=. python scripts/generate_expectations_narrations.py --coverage
"""
from __future__ import annotations
import os, sys

from app.core.local_parity import apply_prod_parity
apply_prod_parity()
os.environ.setdefault("XE_EXPECTATIONS_NARRATOR_ENABLED", "1")

# A standalone entry point that makes paid calls must install the usage ledger,
# or its spend is invisible to llm_usage — the tracker is installed by the API
# process, not by the SDK, so a `python scripts/...` run reads $0 no matter how
# much it costs. There is a test for this and it caught this script.
from app.integrations.llm_usage import ensure_tracking_for_standalone_run
ensure_tracking_for_standalone_run("generate expectations narrations")

from sqlalchemy import text
from app.db import get_engine
from app.engines.expectations.expectations_card import build_card, judgment_pack
from app.engines.expectations.claim_typer import type_claims
from app.engines.expectations import expectations_narrator as nr


def symbols(argv: list[str], conn) -> list[str]:
    picks = [a.upper() for a in argv if not a.startswith("--")]
    if picks:
        return picks
    if "--coverage" in argv:
        return [r[0] for r in conn.execute(text(
            "SELECT DISTINCT symbol FROM coverage_universe "
            "WHERE removed_at IS NULL ORDER BY symbol LIMIT 200"))]
    return ["AVGO", "MSFT", "AMZN", "KO"]


def main() -> int:
    made = cached = skipped = failed = 0
    with get_engine().connect() as conn:
        for sym in symbols(sys.argv[1:], conn):
            card = build_card(sym, conn=conn)
            if not card.get("ok") or not card.get("invertible"):
                print(f"  {sym:6s} skip ({card.get('not_invertible_reason') or card.get('reason')})")
                skipped += 1
                continue
            cid = card.get("card_id")
            if nr.fetch_cached(sym, cid, conn=conn):
                print(f"  {sym:6s} cached (card {cid[:10]})")
                cached += 1
                continue
            claims = (type_claims(sym, "us", conn=conn) or {}).get("claims") or []
            r = nr.narrate(judgment_pack(card), claims)
            if not r.get("ok"):
                print(f"  {sym:6s} FAILED: {r.get('reason')}")
                failed += 1
                continue
            nr.store(sym, cid, card.get("kernel_id"), r, conn=conn)

            # VERIFY THE WRITE THE WAY THE ROUTE WILL READ IT. A store that
            # succeeds while the read finds nothing is invisible: on 2026-08-29
            # ten narrations were written, every call returned success, and none
            # served, because the generating process computed a different
            # card_id than production. Three green signals and no error, since a
            # cache miss is indistinguishable from "not generated yet".
            back = nr.fetch_cached(sym, build_card(sym, conn=conn).get("card_id") or "",
                                   conn=conn)
            if not back:
                print(f"  {sym:6s} WROTE BUT WILL NOT SERVE — the card_id moved "
                      f"between write and read; do not trust this row")
                failed += 1
                continue
            made += 1
            print(f"  {sym:6s} generated + verified ({len(r['why'])} chars, "
                  f"{len(r['cited_claim_ids'])} citations)")
    print(f"\n  generated {made} · already cached {cached} · "
          f"skipped {skipped} · failed {failed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

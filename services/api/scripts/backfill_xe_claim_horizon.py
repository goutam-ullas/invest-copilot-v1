"""Backfill the claim horizon onto stored expectations-engine verdicts.

WHY THIS IS NEEDED AND WHY IT IS FREE
    XE's view is P(beat sector) banded, computed from a distribution the aggregator
    builds at `_LEDGER_HORIZON_DAYS`. The claim has always been dated and
    sector-relative; the horizon was simply never written to the row, so all 449
    stored verdicts looked undated and therefore unscoreable.

    A pipeline re-run would fix that but is NOT free: XE_SEATS_ENABLED=1,
    XE_SEAT_FRONTIER_ENABLED=1 and XE_NARRATOR_ENABLED=1 in prod, so a re-run
    invokes ~5 LLM forecast seats plus a rich narration per symbol. (A recorded
    note calling XE "zero-LLM" reflects the CODE defaults, not prod.)

    This writes the three checklist keys directly. No pipeline, no seats, no
    narrator — genuinely zero LLM spend.

WHY BACKFILLING A CONSTANT IS NOT FABRICATION HERE
    `_LEDGER_HORIZON_DAYS = 365` landed in 67e28fa8 on 2026-07-03 and `git log -L`
    shows exactly one commit ever touching that line — it has never been edited.
    The earliest XE research row is 2026-07-04. So every row in scope was written
    by a pipeline whose aggregate horizon was 365; this recovers a known fact
    rather than asserting one.

    The date floor below enforces that. A row predating the constant must never be
    touched, even if one appears later.

HONESTY PROPERTIES
    * `claim_horizon_basis` is `backfill_constant_2026-07-03`, NOT the
      `xe_ledger_horizon` the pipeline writes. A row told its horizon after the
      fact must stay distinguishable from one that recorded it at write time.
    * Idempotent, and it never overwrites an existing `claim_horizon_days` — a
      pipeline-written value always wins.
    * Dry-run by default. `--write` is required to mutate.

    cd services/api && PYTHONPATH=. python scripts/backfill_xe_claim_horizon.py
    cd services/api && PYTHONPATH=. python scripts/backfill_xe_claim_horizon.py --write
"""
from __future__ import annotations

import argparse
import json
import sys

from sqlalchemy import text

from app.db import get_engine
from app.engines.expectations.expectations_pipeline import _LEDGER_HORIZON_DAYS

MODEL_VERSION = "expectations_engine:v1"
# The constant landed 2026-07-03; nothing before it can be attributed to 365.
RUN_TS_FLOOR = "2026-07-04"
BASIS = "backfill_constant_2026-07-03"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="mutate; otherwise dry-run")
    a = ap.parse_args()

    eng = get_engine()
    stats = {"scanned": 0, "already_had": 0, "unparseable": 0, "to_write": 0, "written": 0}
    targets: list[tuple[int, str]] = []

    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT id, symbol, thesis_json
            FROM analyst_research
            WHERE model_version = :mv
              AND run_ts >= :floor
              AND thesis_json IS NOT NULL
            ORDER BY id
        """), {"mv": MODEL_VERSION, "floor": RUN_TS_FLOOR}).fetchall()

        for rid, sym, tj in rows:
            stats["scanned"] += 1
            try:
                d = tj if isinstance(tj, dict) else json.loads(tj)
                if not isinstance(d, dict):
                    raise ValueError("thesis_json is not an object")
            except Exception:
                stats["unparseable"] += 1
                continue
            chk = d.get("checklist")
            if not isinstance(chk, dict):
                chk = {}
            if chk.get("claim_horizon_days") is not None:
                stats["already_had"] += 1      # pipeline-written value wins
                continue
            chk["claim_horizon_days"] = _LEDGER_HORIZON_DAYS
            chk["claim_horizon_basis"] = BASIS
            chk["claim_reference"] = "sector"
            d["checklist"] = chk
            targets.append((rid, json.dumps(d)))
            stats["to_write"] += 1

    print(json.dumps({
        "mode": "WRITE" if a.write else "DRY-RUN",
        "model_version": MODEL_VERSION,
        "run_ts_floor": RUN_TS_FLOOR,
        "claim_horizon_days": _LEDGER_HORIZON_DAYS,
        "claim_horizon_basis": BASIS,
        **stats,
    }, indent=2))

    if not a.write:
        print("\ndry-run — nothing written. re-run with --write to apply.")
        return 0

    with eng.begin() as conn:
        for rid, payload in targets:
            conn.execute(text("UPDATE analyst_research SET thesis_json = :tj WHERE id = :id"),
                         {"tj": payload, "id": rid})
            stats["written"] += 1
    print(f"\nwritten: {stats['written']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

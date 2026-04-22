"""Phase 7.23k/K4 — one-shot backfill: rebuild target_range + upside_pct + view
for rows where the batch-path bug silently discarded LA verdict values.

Affected rows:
  - model_version = 'lead_analyst:v1'
  - run_ts >= Phase 7.23f re-run cutoff (2026-04-21)
  - checklist_json.per_scenario_blended_prices is populated (agent authored
    Phase 7.5+ scenarios)
  - checklist_json.expected_price is populated (reconciler computed it before
    view-derivation broke from current_price=None)
  - AND either:
      * target_range is NULL / empty (Bug C — NFLX, AMD, AVGO)
      * target_range.target_base ≠ per_scenario_blended_prices.base (Bug B
        TSLA-clamp class, or Bug MSFT quant-used class)
      * view = 'NEUTRAL' AND |expected_price / current − 1| > 0.10
        (Bug A — view defaulted because current_price=None at reconciler)

For each affected row:
  1. Read per_scenario_blended_prices → target_low/base/high.
  2. Read checklist.expected_price (already computed correctly).
  3. Derive price from price_snapshot.price.
  4. Compute upside_pct = expected / price − 1.
  5. Compute view = POSITIVE if upside ≥ +10%, NEGATIVE if ≤ −10%, else NEUTRAL.
  6. UPDATE analyst_research SET target_range, upside_pct, view = new values
     AND checklist_json |= {'_k4_backfilled': true, '_k4_prior_view': <old>, ...}

Idempotent — skips rows where checklist_json._k4_backfilled is true.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from sqlalchemy import text

from app.db import get_engine

log = logging.getLogger("backfill_la_target_range")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


VIEW_BAND = 0.10


def _derive_view(expected: float, current: float) -> str:
    if not (current and current > 0):
        return "NEUTRAL"
    pct = (expected - current) / current
    if pct >= VIEW_BAND:
        return "POSITIVE"
    if pct <= -VIEW_BAND:
        return "NEGATIVE"
    return "NEUTRAL"


SELECT_CANDIDATES_SQL = """
SELECT id, symbol, run_ts, view, conviction, upside_pct,
       target_range::text AS tr_txt,
       price_snapshot::text AS ps_txt,
       checklist_json::text AS cj_txt
FROM analyst_research
WHERE model_version = 'lead_analyst:v1'
  AND run_ts >= '2026-04-21 00:00:00+00'
  AND checklist_json ? 'per_scenario_blended_prices'
  AND checklist_json ? 'expected_price'
  AND COALESCE((checklist_json->>'_k4_backfilled')::boolean, FALSE) IS NOT TRUE
  {symbol_filter}
ORDER BY run_ts DESC
{limit_clause}
"""


UPDATE_SQL = """
UPDATE analyst_research
SET view = :view,
    upside_pct = :upside_pct,
    target_range = CAST(:target_range AS jsonb),
    checklist_json = checklist_json || CAST(:patch AS jsonb)
WHERE id = :id
"""


def _as_dict(s: str | None) -> dict:
    if not s:
        return {}
    try:
        v = json.loads(s)
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true",
                   help="Print planned changes without writing")
    p.add_argument("--limit", type=int, default=0, help="Cap rows processed (0=all)")
    p.add_argument("--symbol", type=str, default="", help="Only process this symbol")
    args = p.parse_args(argv)

    sym_filter = "AND symbol = :symbol" if args.symbol else ""
    limit_clause = f"LIMIT {args.limit}" if args.limit > 0 else ""
    sql = SELECT_CANDIDATES_SQL.format(
        symbol_filter=sym_filter, limit_clause=limit_clause,
    )

    eng = get_engine()
    with eng.connect() as c:
        params = {"symbol": args.symbol} if args.symbol else {}
        rows = [dict(r._mapping) for r in c.execute(text(sql), params).fetchall()]

    log.info("Found %d candidate rows (dry_run=%s)", len(rows), args.dry_run)
    if not rows:
        return 0

    n_fixed = 0
    n_skipped = 0
    n_error = 0

    for i, row in enumerate(rows, start=1):
        sym = row["symbol"]
        rid = row["id"]
        old_view = row["view"]
        old_upside = row["upside_pct"]
        old_tr = _as_dict(row["tr_txt"])
        ps = _as_dict(row["ps_txt"])
        cj = _as_dict(row["cj_txt"])

        price = ps.get("price")
        if not isinstance(price, (int, float)) or price <= 0:
            log.debug("[%d/%d] %s id=%s — no valid price, skip", i, len(rows), sym, rid)
            n_skipped += 1
            continue

        psbp = cj.get("per_scenario_blended_prices") or {}
        if not isinstance(psbp, dict):
            n_skipped += 1
            continue
        bear = psbp.get("bear")
        base = psbp.get("base")
        bull = psbp.get("bull")
        expected = cj.get("expected_price")
        probs = cj.get("scenario_probabilities")

        # Skip if essential LA values absent
        if base is None or expected is None:
            n_skipped += 1
            continue

        new_tr = {
            "available": True,
            "target_low": bear,
            "target_base": base,
            "target_high": bull,
            "expected": expected,
            "probabilities": probs,
            "methods": ["lead_analyst_scenarios"],
            "backfilled": "phase_7_23k",
        }
        try:
            new_upside = float(expected) / float(price) - 1.0
            new_view = _derive_view(float(expected), float(price))
        except Exception as e:
            log.warning("[%d/%d] %s id=%s — compute failed: %s", i, len(rows), sym, rid, e)
            n_error += 1
            continue

        # Did anything actually change?
        unchanged = (
            old_view == new_view
            and isinstance(old_upside, (int, float))
            and abs((old_upside or 0) - new_upside) < 1e-4
            and old_tr.get("target_base") == base
        )
        if unchanged:
            log.debug("[%d/%d] %s id=%s — already correct", i, len(rows), sym, rid)
            n_skipped += 1
            continue

        patch = {
            "_k4_backfilled": True,
            "_k4_prior_view": old_view,
            "_k4_prior_upside": old_upside,
            "_k4_prior_target_base": old_tr.get("target_base"),
        }

        log.info(
            "[%d/%d] %s id=%s  view %s→%s  upside %s→%+.3f  tb %s→%s",
            i, len(rows), sym, rid,
            old_view, new_view, old_upside, new_upside,
            old_tr.get("target_base"), base,
        )

        if args.dry_run:
            continue

        try:
            with eng.begin() as c:
                c.execute(text(UPDATE_SQL), {
                    "id": rid,
                    "view": new_view,
                    "upside_pct": new_upside,
                    "target_range": json.dumps(new_tr),
                    "patch": json.dumps(patch),
                })
            n_fixed += 1
        except Exception as e:
            log.warning("[%d/%d] %s id=%s — UPDATE failed: %s", i, len(rows), sym, rid, e)
            n_error += 1

    log.info(
        "Summary: fixed=%d skipped=%d errors=%d total=%d",
        n_fixed, n_skipped, n_error, len(rows),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

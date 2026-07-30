"""Phase 7.23m — regenerate narrative for rows whose view was flipped by
the Phase 7.23k backfill.

Context: Phase 7.23k (`backfill_la_target_range.py`) rebuilt view,
upside_pct, and target_range for 89 rows where the batch path had
silently discarded LA verdict values. 60 of those 89 rows had their
`view` flip from NEUTRAL to POSITIVE/NEGATIVE. But K4 did NOT touch
`thesis` or re-run the narrative composer. Result: prose says "Neutral
view on X..." while the view column says NEGATIVE. User-visible drift.

This script closes that gap. For each affected row:
  1. Reconstruct the verdict dict from the DB row + checklist_json,
     using the post-K4 (correct) view / target_range / expected_price.
  2. Call `generate_final_narrative(verdict, symbol, current_price, sector)`.
  3. UPDATE analyst_research SET thesis, checklist_json |= narrative patch.

Idempotent — checks `checklist_json._k4_narrative_regenerated=true` to
skip already-regenerated rows. Adds the flag to each row it processes.

Fallback when LLM fails: drop to `thesis_canonical` (deterministic
template, LA-consistent by construction). Agent draft is never used as
fallback — it's the source of the drift.

Cost estimate: ~60 rows × ~$0.05/call (Opus) = ~$3.
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from sqlalchemy import text

from app.db import get_engine
from app.engines.narrative_composer import generate_final_narrative

log = logging.getLogger("regen_narrative_post_k4")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


SELECT_CANDIDATES_SQL = """
SELECT id, symbol, run_ts, view, conviction, upside_pct,
       target_range::text AS tr_txt,
       price_snapshot::text AS ps_txt,
       thesis,
       checklist_json::text AS cj_txt
FROM analyst_research
WHERE (checklist_json->>'_k4_backfilled')::boolean = true
  AND (checklist_json->>'_k4_prior_view') != view
  AND COALESCE((checklist_json->>'_k4_narrative_regenerated')::boolean, FALSE) IS NOT TRUE
  {symbol_filter}
ORDER BY symbol
{limit_clause}
"""


UPDATE_SQL = """
UPDATE analyst_research
SET thesis = :thesis,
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


def _reconstruct_verdict(row: dict) -> tuple[dict, float | None]:
    """Rebuild a verdict shape the composer can consume.

    Returns (verdict_dict, current_price).
    """
    cj = _as_dict(row["cj_txt"])
    tr = _as_dict(row["tr_txt"])
    ps = _as_dict(row["ps_txt"])
    current_price = ps.get("price") if isinstance(ps, dict) else None

    verdict = {
        # Post-K4 authoritative view (may differ from pre-K4 prose).
        "view": row["view"],
        "conviction_score": row["conviction"],
        "thesis": row["thesis"] or "",  # pre-regen prose; composer sees as agent draft

        # Targets — K4 wrote them to match per_scenario_blended_prices.
        "target_base": tr.get("target_base"),
        "target_low": tr.get("target_low"),
        "target_high": tr.get("target_high"),
        "expected_price": tr.get("expected") or cj.get("expected_price"),

        # Scenario probabilities (LA-authored).
        "scenario_probabilities": cj.get("scenario_probabilities"),
        "per_scenario_assumptions": cj.get("per_scenario_assumptions"),
        "per_scenario_blended_prices": cj.get("per_scenario_blended_prices"),

        # Context fields the composer uses.
        "catalysts": cj.get("catalysts") or [],
        "caveats": cj.get("caveats") or [],
        "bull_cases": cj.get("bull_cases") or [],
        "bear_cases": cj.get("bear_cases") or [],
        "methodology_used": cj.get("methodology_used") or [],
        "risk_reward_ratio": cj.get("risk_reward_ratio"),
        "time_to_catalyst_days": cj.get("time_to_catalyst_days"),
        "reverse_dcf": cj.get("reverse_dcf"),
        "sensitivity_analysis": cj.get("sensitivity_analysis"),

        # Fallback chain inputs.
        "thesis_canonical": cj.get("thesis_canonical"),
    }
    return verdict, current_price


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true",
                   help="Print planned changes without writing")
    p.add_argument("--limit", type=int, default=0, help="Cap rows processed (0=all)")
    p.add_argument("--symbol", type=str, default="", help="Only process this symbol")
    p.add_argument("--sleep", type=float, default=0.5,
                   help="Seconds between rows to respect Anthropic RPS")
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

    n_ok = 0
    n_canonical = 0
    n_skipped = 0
    n_error = 0

    for i, row in enumerate(rows, start=1):
        sym = row["symbol"]
        rid = row["id"]
        try:
            verdict, current_price = _reconstruct_verdict(row)
        except Exception as e:
            log.warning("[%d/%d] %s id=%s — reconstruct failed: %s", i, len(rows), sym, rid, e)
            n_error += 1
            continue

        try:
            narrative = generate_final_narrative(
                verdict=verdict,
                symbol=sym,
                current_price=current_price,
                sector=None,
            )
        except Exception as e:
            log.warning("[%d/%d] %s id=%s — composer crashed: %s", i, len(rows), sym, rid, e)
            n_error += 1
            continue

        new_thesis = None
        narrative_source = None
        if narrative.get("_narrative_ok"):
            new_thesis = narrative["thesis"]
            narrative_source = "llm_post_reconcile"
            n_ok += 1
        else:
            canonical = verdict.get("thesis_canonical") or ""
            if canonical:
                new_thesis = canonical
                narrative_source = "canonical_template"
                n_canonical += 1
            else:
                log.warning(
                    "[%d/%d] %s id=%s — LLM failed (%s) AND no canonical; skipping",
                    i, len(rows), sym, rid, narrative.get("_fallback_reason", "?"),
                )
                n_skipped += 1
                continue

        patch = {
            "_k4_narrative_regenerated": True,
            "_narrative_source": narrative_source,
            "_narrative_model": narrative.get("_narrative_model"),
            # Capture pre-regen prose for audit.
            "_k4_prior_thesis": (row.get("thesis") or "")[:500],
        }
        if not narrative.get("_narrative_ok"):
            patch["_narrative_fallback_reason"] = narrative.get("_fallback_reason")
        else:
            for k in ("explanation_short", "why_now", "primary_risk", "variant_perception"):
                v = narrative.get(k)
                if v:
                    patch[k] = v

        log.info(
            "[%d/%d] %s id=%s view=%s source=%s  new_thesis_head=%r",
            i, len(rows), sym, rid, row["view"], narrative_source,
            (new_thesis or "")[:90],
        )

        if args.dry_run:
            continue

        try:
            with eng.begin() as c:
                c.execute(text(UPDATE_SQL), {
                    "id": rid,
                    "thesis": new_thesis,
                    "patch": json.dumps(patch),
                })
        except Exception as e:
            log.warning("[%d/%d] %s id=%s — UPDATE failed: %s", i, len(rows), sym, rid, e)
            n_error += 1

        if args.sleep > 0 and not args.dry_run:
            time.sleep(args.sleep)

    log.info(
        "Summary: ok=%d canonical=%d skipped=%d errors=%d total=%d",
        n_ok, n_canonical, n_skipped, n_error, len(rows),
    )
    return 0


if __name__ == "__main__":
    # Standalone entry point: install the llm_usage ledger, which is
    # otherwise only applied by main.py's startup patch — without it this
    # script spends real money invisibly.
    from app.integrations.llm_usage import ensure_tracking_for_standalone_run
    ensure_tracking_for_standalone_run('regen narrative post k4')

    sys.exit(main())

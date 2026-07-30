"""Phase 7.23 — backfill: regenerate narratives for historical rows
that were persisted before the post-reconciliation composer shipped.

Targets every `analyst_research` row where:
  • model_version = 'lead_analyst:v1'                       AND
  • checklist_json->>'_narrative_source' IS NULL            AND
  • thesis IS NOT NULL AND thesis != ''

For each row:
  1. Reconstruct the verdict dict from the row's columns + checklist_json.
  2. Call `generate_final_narrative(verdict, symbol, current_price, sector)`.
  3. UPDATE the row: new thesis + checklist_json patch with
     `_narrative_source`, `_narrative_model`, `_thesis_draft_agent`,
     `_narrative_fallback_reason` (if fallback), etc.

Idempotent — checks `_narrative_source` presence to skip already-done rows.
Rate-limited to respect Anthropic RPS (sleeps between rows).

Usage:
  Local (dry-run):  PYTHONPATH=. python -m scripts.backfill_narratives --dry-run
  Local (live):     PYTHONPATH=. python -m scripts.backfill_narratives
  Fly:              flyctl ssh console --app api-morning-silence-6501 \
                      -C 'cd /app && python -m scripts.backfill_narratives'

Flags:
  --dry-run        Do not update the DB; print what would change.
  --limit N        Only process the first N candidate rows.
  --symbol SYM     Only process rows for this symbol (testing).
  --sleep N        Seconds between rows (default 0.6 to stay under RPS).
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

log = logging.getLogger("backfill_narratives")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


SELECT_CANDIDATES_SQL = """
SELECT id, symbol, region, run_ts, view, conviction, thesis,
       upside_pct, target_range::text, checklist_json::text
FROM analyst_research
WHERE model_version = 'lead_analyst:v1'
  AND thesis IS NOT NULL
  AND thesis != ''
  AND (checklist_json->>'_narrative_source') IS NULL
  {symbol_filter}
ORDER BY run_ts DESC
{limit_clause}
"""


# Latest-row-per-symbol variant. Rationale: the UI reads the latest row
# per symbol via `DISTINCT ON`, so that's the only row whose narrative
# users see. Older rows are audit trail — preserving the original
# agent-draft thesis there is actually informative (shows how prose has
# evolved over time). Saves ~5x the LLM cost on a universe batch.
SELECT_LATEST_PER_SYMBOL_SQL = """
SELECT id, symbol, region, run_ts, view, conviction, thesis,
       upside_pct, target_range::text, checklist_json::text
FROM (
    SELECT DISTINCT ON (symbol) *
    FROM analyst_research
    WHERE model_version = 'lead_analyst:v1'
      AND thesis IS NOT NULL
      AND thesis != ''
    ORDER BY symbol, run_ts DESC
) latest
WHERE (checklist_json->>'_narrative_source') IS NULL
  {symbol_filter}
ORDER BY run_ts DESC
{limit_clause}
"""


UPDATE_ROW_SQL = """
UPDATE analyst_research
SET thesis = :thesis,
    checklist_json = checklist_json || CAST(:patch AS jsonb)
WHERE id = :id
"""


def _reconstruct_verdict(row: dict) -> dict:
    """Rebuild the verdict dict from a DB row.

    analyst_research stores target_range + upside_pct at the top level and
    everything else inside checklist_json. The narrative composer reads
    target_low/base/high, expected_price, scenario_probabilities,
    per_scenario_assumptions, catalysts, caveats, etc. — all of which
    live in checklist_json per `persist_verdict`.
    """
    ck = json.loads(row["checklist_json"] or "{}")
    tr = json.loads(row["target_range"] or "{}") if row.get("target_range") else {}

    verdict = {
        "view": row.get("view"),
        "conviction_score": row.get("conviction"),
        "thesis": row.get("thesis") or "",
        "upside_pct": row.get("upside_pct"),
        # From target_range
        "target_base": tr.get("target_base"),
        "target_low": tr.get("target_low"),
        "target_high": tr.get("target_high"),
        "expected_price": tr.get("expected") or ck.get("expected_price"),
        # From checklist_json (persist_verdict mirrors these fields back)
        "scenario_probabilities": ck.get("scenario_probabilities"),
        "per_scenario_assumptions": ck.get("per_scenario_assumptions"),
        "per_scenario_blended_prices": ck.get("per_scenario_blended_prices"),
        "per_scenario_method_prices": ck.get("per_scenario_method_prices"),
        "methodology_used": ck.get("methodology_used") or [],
        "bull_cases": ck.get("bull_cases") or [],
        "bear_cases": ck.get("bear_cases") or [],
        "catalysts": ck.get("catalysts") or [],
        "caveats": ck.get("caveats") or [],
        "variant_perception": ck.get("variant_perception"),
        "risk_reward_ratio": ck.get("risk_reward_ratio"),
        "time_to_catalyst_days": ck.get("time_to_catalyst_days"),
        "reverse_dcf": ck.get("reverse_dcf"),
        "sensitivity_analysis": ck.get("sensitivity_analysis"),
        "thesis_canonical": ck.get("thesis_canonical"),
    }
    return verdict


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="Do not update the DB; print what would change")
    parser.add_argument("--limit", type=int, default=0,
                        help="Only process the first N candidate rows (0=all)")
    parser.add_argument("--symbol", type=str, default="",
                        help="Only process rows for this symbol")
    parser.add_argument("--sleep", type=float, default=0.6,
                        help="Seconds between rows to respect Anthropic RPS")
    parser.add_argument("--latest-only", action="store_true",
                        help=(
                            "Only backfill the latest row per symbol "
                            "(what the UI actually displays). Default: all "
                            "historical rows in the audit trail."
                        ))
    args = parser.parse_args(argv)

    eng = get_engine()
    sym_filter = "AND symbol = :symbol" if args.symbol else ""
    limit_clause = f"LIMIT {args.limit}" if args.limit > 0 else ""
    sql_template = SELECT_LATEST_PER_SYMBOL_SQL if args.latest_only else SELECT_CANDIDATES_SQL
    sql = sql_template.format(
        symbol_filter=sym_filter, limit_clause=limit_clause
    )

    with eng.connect() as c:
        params = {"symbol": args.symbol} if args.symbol else {}
        rows = [dict(r._mapping) for r in c.execute(text(sql), params).fetchall()]

    log.info("Found %d candidate rows (dry_run=%s)", len(rows), args.dry_run)
    if not rows:
        return 0

    n_ok = 0
    n_canonical = 0
    n_error = 0
    n_skipped = 0

    for i, row in enumerate(rows, start=1):
        sym = row["symbol"]
        rid = row["id"]
        log.info(
            "[%d/%d] %s id=%s run_ts=%s view=%s — regenerating narrative",
            i, len(rows), sym, rid, row["run_ts"], row["view"],
        )

        try:
            verdict = _reconstruct_verdict(row)
            # Current price is not stored on analyst_research; derive from
            # target_base / upside_pct if possible: target_base = price*(1+upside)
            current_price = None
            upside = verdict.get("upside_pct")
            tb = verdict.get("target_base")
            if isinstance(upside, (int, float)) and isinstance(tb, (int, float)) and (1 + upside) > 0:
                current_price = tb / (1 + upside)

            narrative = generate_final_narrative(
                verdict=verdict,
                symbol=sym,
                current_price=current_price,
                sector=None,  # sector isn't stored on analyst_research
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
                log.info(
                    "[%d/%d] %s — LLM failed (%s); using canonical template",
                    i, len(rows), sym, narrative.get("_fallback_reason", "?"),
                )
            else:
                log.warning(
                    "[%d/%d] %s — LLM failed AND no canonical (reason=%s); skipping",
                    i, len(rows), sym, narrative.get("_fallback_reason", "?"),
                )
                n_skipped += 1
                continue

        # Build the checklist patch.
        patch = {
            "_narrative_source": narrative_source,
            "_narrative_model": narrative.get("_narrative_model"),
            "_thesis_draft_agent": {
                # Snapshot the pre-backfill prose for debug / audit.
                "thesis": row.get("thesis"),
            },
        }
        if not narrative.get("_narrative_ok"):
            patch["_narrative_fallback_reason"] = narrative.get("_fallback_reason")
        else:
            # On success, also update the fine-grained narrative fields so
            # downstream UIs stay in sync if they read those directly.
            for k in ("explanation_short", "why_now", "primary_risk", "variant_perception"):
                v = narrative.get(k)
                if v:
                    patch[k] = v

        if args.dry_run:
            log.info("  DRY-RUN would set thesis=%r", (new_thesis or "")[:120])
            log.info("  DRY-RUN patch=%s", list(patch.keys()))
            continue

        try:
            with eng.begin() as c:
                c.execute(text(UPDATE_ROW_SQL), {
                    "id": rid,
                    "thesis": new_thesis,
                    "patch": json.dumps(patch),
                })
            log.info("  UPDATED id=%s source=%s", rid, narrative_source)
        except Exception as e:
            log.warning("  UPDATE failed id=%s: %s", rid, e)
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
    ensure_tracking_for_standalone_run('backfill narratives')

    sys.exit(main())

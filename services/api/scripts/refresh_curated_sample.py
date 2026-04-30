#!/usr/bin/env python3
"""
refresh_curated_sample.py — Phase CC Week 2 helper.

Ensures every symbol in the curated 13-symbol sample (10 equity + 3 ETF)
has gone through the FULL Phase 7.5+ Lead Analyst pipeline before
accuracy_rigor evals score it.

Usage:
  # Dry-run: report which sample symbols are missing a full-pipeline row
  python -m scripts.refresh_curated_sample --dry-run

  # Actually re-trigger LA on the missing symbols
  python -m scripts.refresh_curated_sample --execute

  # Force re-trigger ALL sample symbols (e.g., after LA prompt change)
  python -m scripts.refresh_curated_sample --execute --force-all

Cost: each LA run is ~$2.50 on Opus 4.7 with caching. The full sample
(13 symbols) is ~$32. Run on prompt-engineering iterations as needed.

Pre-flight check criteria (must hold for every row to be considered
"full pipeline"):
  - checklist._narrative_source ∈ {llm_post_reconcile, canonical_template}
  - checklist.per_scenario_assumptions IS NOT NULL
  - target_range.target_base populated
  - thesis non-empty
  - run_ts within --max-age-days (default 7)
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

# Make the script runnable from the services/api directory.
import os
_HERE = os.path.dirname(os.path.abspath(__file__))
_API_ROOT = os.path.dirname(_HERE)
if _API_ROOT not in sys.path:
    sys.path.insert(0, _API_ROOT)

from app.db import get_engine
from app.evals.curated_sample import all_symbols, panel_metadata


log = logging.getLogger("refresh_curated_sample")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def _safe_float(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _json_loads_safe(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return None


def _row_status(row: dict, max_age_days: int) -> tuple[bool, str | None]:
    """Same gate as eval_numeric_consistency._is_full_pipeline_row, plus age."""
    if not row:
        return False, "no_row"
    if not row.get("thesis"):
        return False, "no_thesis"

    ck = _json_loads_safe(row.get("checklist_json"))
    if not isinstance(ck, dict):
        return False, "checklist_invalid"

    src = ck.get("_narrative_source")
    if src not in ("llm_post_reconcile", "canonical_template"):
        return False, f"narrative_source={src!r}"

    if ck.get("per_scenario_assumptions") is None:
        return False, "no_per_scenario_assumptions"

    tr = _json_loads_safe(row.get("target_range_json")) or {}
    if not isinstance(tr, dict) or _safe_float(tr.get("target_base")) is None:
        return False, "no_target_base"

    # Age check
    ts_raw = row.get("run_ts")
    if ts_raw:
        try:
            ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age = datetime.now(timezone.utc) - ts
            if age > timedelta(days=max_age_days):
                return False, f"stale (age={age.days}d > {max_age_days}d)"
        except Exception:
            return False, "ts_parse_failed"

    return True, None


def check_sample(max_age_days: int = 7) -> tuple[list[str], list[dict]]:
    """Inspect each curated symbol's analyst_research row.

    Returns (passing_symbols, needs_refresh) where `needs_refresh` is a
    list of {symbol, reason, run_ts} for missing/stale rows.
    """
    eng = get_engine()
    passing: list[str] = []
    needs_refresh: list[dict] = []

    with eng.connect() as conn:
        for sym in all_symbols():
            try:
                r = conn.execute(text("""
                    SELECT symbol, thesis, target_range_json, checklist_json, run_ts
                    FROM analyst_research
                    WHERE symbol = :sym
                      AND thesis IS NOT NULL AND thesis != ''
                    ORDER BY run_ts DESC
                    LIMIT 1
                """), {"sym": sym}).mappings().first()
            except Exception as e:
                log.warning("query failed for %s: %s", sym, e)
                needs_refresh.append({"symbol": sym, "reason": f"query_error: {e}", "run_ts": None})
                continue

            row = dict(r) if r else {}
            ok, reason = _row_status(row, max_age_days=max_age_days)
            if ok:
                passing.append(sym)
            else:
                needs_refresh.append({
                    "symbol": sym,
                    "reason": reason or "unknown",
                    "run_ts": str(row.get("run_ts")) if row else None,
                })
    return passing, needs_refresh


def trigger_la(symbols: list[str]) -> dict:
    """Invoke run_analyst_latest with symbols_override for each symbol.

    Imported lazily so the script's --dry-run mode doesn't pull the LA
    pipeline imports (which require an LLM API key).
    """
    from app.engines.analyst import run_analyst_latest

    log.info("Triggering LA for %d symbols: %s", len(symbols), ", ".join(symbols))
    result = run_analyst_latest(symbols_override=symbols, region="us", user_id=None)
    return {
        "ok": bool(result.get("ok", True)),
        "n_symbols": len(symbols),
        "result": result,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Refresh curated-sample LA rows for accuracy_rigor evals.")
    ap.add_argument("--dry-run", action="store_true",
                    help="Report status only; do not trigger LA.")
    ap.add_argument("--execute", action="store_true",
                    help="Re-trigger LA for symbols missing full-pipeline rows.")
    ap.add_argument("--force-all", action="store_true",
                    help="Refresh ALL sample symbols even if they already pass.")
    ap.add_argument("--max-age-days", type=int, default=7,
                    help="Max age (days) of run_ts before a row is considered stale.")
    args = ap.parse_args()

    if not args.dry_run and not args.execute:
        ap.error("Specify either --dry-run or --execute")

    log.info("Curated sample (CC2): %d symbols", len(all_symbols()))
    panel = panel_metadata()
    log.info("  Equity: %s", ", ".join(s["symbol"] for s in panel["equity"]))
    log.info("  ETF:    %s", ", ".join(s["symbol"] for s in panel["etf"]))

    passing, needs_refresh = check_sample(max_age_days=args.max_age_days)
    log.info("Status: %d passing, %d needs refresh", len(passing), len(needs_refresh))
    for entry in needs_refresh:
        log.info("  ✗ %s: %s (run_ts=%s)", entry["symbol"], entry["reason"], entry["run_ts"])
    for sym in passing:
        log.info("  ✓ %s", sym)

    if args.dry_run:
        log.info("Dry run — no LA triggered.")
        return 0

    # Execute mode.
    targets = all_symbols() if args.force_all else [e["symbol"] for e in needs_refresh]
    if not targets:
        log.info("All sample symbols pass; nothing to refresh.")
        return 0

    log.info("About to trigger LA for %d symbols (~$%.2f at $2.50/symbol)",
             len(targets), len(targets) * 2.50)
    res = trigger_la(targets)
    log.info("Result: ok=%s n=%d", res["ok"], res["n_symbols"])

    # Re-check.
    passing2, needs_refresh2 = check_sample(max_age_days=args.max_age_days)
    log.info("Post-refresh: %d passing, %d still needs refresh", len(passing2), len(needs_refresh2))
    for entry in needs_refresh2:
        log.warning("  ✗ %s: %s", entry["symbol"], entry["reason"])

    return 0 if not needs_refresh2 else 1


if __name__ == "__main__":
    sys.exit(main())

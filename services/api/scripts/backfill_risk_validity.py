"""D6 V2 — initial population of risk_validity_overlay.

Runs risk_validity_engine.refresh_symbol against the universe in tier
order: active_coverage first (validation), then watching, then cold.
Surfaces yield stats so we can see what % of risks the news flow has
actually superseded across the universe.

Expected outcomes (per the plan):
  ~5-10% of risks superseded   (tariff, regulatory, supply-chain currently)
  ~10-15% partially_resolved
  ~70%+ still_operative

Usage:
  flyctl ssh console -C "bash -lc 'cd /app && PYTHONPATH=. \\
    python scripts/backfill_risk_validity.py [--tier=active_coverage] \\
      [--symbols=AAPL,MSFT] [--limit=20] [--sleep=0]'"
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time

sys.path.insert(0, ".")

log = logging.getLogger("backfill_risk_validity")
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")


def main():
    parser = argparse.ArgumentParser(description="Backfill risk_validity_overlay")
    parser.add_argument(
        "--tier", type=str, default="active_coverage",
        help="active_coverage | watching | cold",
    )
    parser.add_argument(
        "--symbols", type=str, default="",
        help="Comma-separated symbol list (overrides tier auto-discovery)",
    )
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--sleep", type=float, default=0.0)
    args = parser.parse_args()

    from app.engines.risk_validity_engine import (
        refresh_symbol,
        run_validity_refresh_batch,
        RISK_VALIDITY_ENABLED,
        _eligible_symbols_for_tier,
    )
    if not RISK_VALIDITY_ENABLED:
        log.error("RISK_VALIDITY_ENABLED is unset — set it to 1 in env first")
        sys.exit(1)

    explicit = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    if explicit:
        log.info("processing %d explicit symbols tier=%s", len(explicit), args.tier)
        stats = {"scanned": 0, "ok": 0, "no_items": 0, "errors": 0,
                 "items_evaluated": 0, "rows_persisted": 0,
                 "status_counts": {}}
        for sym in explicit:
            stats["scanned"] += 1
            r = refresh_symbol(sym, tier=args.tier)
            if not r.get("ok"):
                stats["errors"] += 1
                log.warning("[%s] failed: %s", sym, r)
                continue
            if r.get("reason") == "no_items":
                stats["no_items"] += 1
                log.info("[%s] no items to validate", sym)
                continue
            stats["ok"] += 1
            stats["items_evaluated"] += int(r.get("items_evaluated") or 0)
            stats["rows_persisted"] += int(r.get("rows_persisted") or 0)
            for k, v in (r.get("status_counts") or {}).items():
                stats["status_counts"][k] = stats["status_counts"].get(k, 0) + int(v or 0)
            log.info(
                "[%s] evaluated=%d persisted=%d status_counts=%s",
                sym, r.get("items_evaluated"), r.get("rows_persisted"),
                r.get("status_counts"),
            )
            if args.sleep:
                time.sleep(args.sleep)
        log.info("done: %s", json.dumps(stats, indent=2))
        return

    # Tier-driven sweep
    result = run_validity_refresh_batch(
        tier=args.tier, limit=args.limit, pace_seconds=args.sleep,
    )
    log.info("batch result: %s", json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

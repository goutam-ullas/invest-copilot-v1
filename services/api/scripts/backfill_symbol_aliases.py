"""One-shot backfill — find junk entries in coverage_universe and
rewrite them to their canonical tickers via symbol_resolver.

Resolves EVERY active row through the symbol resolver and flags any
where the canonical_ticker differs from the stored symbol. Naively
regex-filtering by "looks like a ticker" misses the most common
failure mode — company names typed in all-uppercase ("APPLE",
"ENOVIX") match the ticker pattern but resolve to different
canonicals (AAPL, ENVX).

Strategy:
  1. Pull every active coverage_universe row.
  2. For each, run resolve_and_cache (uses the alias cache so
     repeats are cheap).
  3. If canonical_ticker != stored symbol AND confidence ≥ 0.7,
     rewrite. Lower-confidence matches are logged for human review.
  4. Tickers we already know locally short-circuit before the
     external call (cached + cheap).

Run from services/api/:
    PYTHONPATH=. .venv/bin/python scripts/backfill_symbol_aliases.py

Idempotent — after the first run, the alias cache makes repeat
invocations near-instant.
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone

from sqlalchemy import text


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("backfill_symbol_aliases")

    try:
        from app.db import get_engine
        from app.engines.symbol_resolver import resolve_and_cache
    except Exception as e:
        log.error("backfill: import failed (run from services/api/): %s", e)
        return 1

    eng = get_engine()

    # Pull all currently-active coverage_universe rows.
    with eng.connect() as conn:
        rows = conn.execute(text("""
            SELECT id, user_id, symbol, region, tier
              FROM coverage_universe
             WHERE removed_at IS NULL
        """)).fetchall()

    candidates = [
        dict(r._mapping) if hasattr(r, "_mapping") else dict(r)
        for r in rows
    ]
    candidates = [c for c in candidates if (c.get("symbol") or "").strip()]

    log.info("backfill: scanning %d active row(s)", len(candidates))
    if not candidates:
        log.info("backfill: nothing to do")
        return 0

    n_fixed = 0
    n_low_conf = 0
    n_unresolved = 0
    n_unchanged = 0

    for row in candidates:
        sym = row["symbol"]
        try:
            result = resolve_and_cache(sym)
        except Exception as e:
            log.warning("backfill: resolve(%r) raised: %s", sym, e)
            n_unresolved += 1
            continue
        canonical = result.get("canonical_ticker")
        confidence = float(result.get("confidence") or 0.0)
        name = result.get("resolved_name") or "?"

        if not canonical:
            log.info("UNRESOLVED  %-30s user=%s", sym, row["user_id"])
            n_unresolved += 1
            continue
        if canonical == sym:
            n_unchanged += 1
            continue
        if confidence < 0.7:
            log.info(
                "LOW-CONF    %s -> %s (%.2f, %s)  user=%s  [NOT WRITTEN]",
                sym, canonical, confidence, name, row["user_id"],
            )
            n_low_conf += 1
            continue

        # eng.begin() = managed transaction context (auto-commits on
        # __exit__). Per-row commit so a single bad row doesn't roll
        # back the rest of the batch.
        try:
            with eng.begin() as conn:
                conn.execute(
                    text("""
                        UPDATE coverage_universe
                           SET symbol = :new_sym,
                               coverage_notes = CASE
                                 WHEN coverage_notes IS NULL OR coverage_notes = ''
                                   THEN :note
                                 ELSE coverage_notes || ' ' || :note
                               END
                         WHERE id = :id
                    """),
                    {
                        "new_sym": canonical,
                        "note": f"[backfill {datetime.now(timezone.utc).date().isoformat()}: resolved from {sym!r}]",
                        "id": row["id"],
                    },
                )
            log.info(
                "FIXED       %s -> %s (%.2f, %s)  user=%s",
                sym, canonical, confidence, name, row["user_id"],
            )
            n_fixed += 1
        except Exception as e:
            log.warning("backfill: update failed id=%s: %s", row["id"], e)

    log.info(
        "backfill: done — fixed=%d low_conf=%d unresolved=%d unchanged=%d",
        n_fixed, n_low_conf, n_unresolved, n_unchanged,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

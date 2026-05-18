"""One-shot backfill — find non-ticker entries in coverage_universe
and rewrite them to their canonical tickers via symbol_resolver.

Scans coverage_universe for rows where `removed_at IS NULL` and the
`symbol` value doesn't match the canonical ticker pattern
(^[A-Z][A-Z0-9\\.\\-]{0,9}$). For each, runs resolve_and_cache and
updates the row's symbol IF the resolver returned a confident match
(confidence ≥ 0.7). Lower-confidence matches are logged but NOT
written automatically — they get surfaced for a human review step.

Run from services/api/:
    PYTHONPATH=. .venv/bin/python scripts/backfill_symbol_aliases.py

Idempotent — after the first run, repeat invocations report 0 fixes.
"""
from __future__ import annotations

import logging
import re
import sys
from datetime import datetime, timezone

from sqlalchemy import text


_TICKER_PATTERN = re.compile(r"^[A-Z][A-Z0-9\.\-]{0,9}$")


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

    candidates: list[dict] = []
    for r in rows:
        d = dict(r._mapping) if hasattr(r, "_mapping") else dict(r)
        sym = (d.get("symbol") or "").strip()
        if not sym:
            continue
        # Already canonical-looking — leave alone.
        if _TICKER_PATTERN.match(sym):
            continue
        candidates.append(d)

    log.info("backfill: found %d candidate row(s) to attempt", len(candidates))
    if not candidates:
        log.info("backfill: nothing to do")
        return 0

    n_fixed = 0
    n_low_conf = 0
    n_unresolved = 0
    n_unchanged = 0

    with eng.connect() as conn:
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
                    "LOW-CONF    %s → %s (%.2f, %s)  user=%s  [NOT WRITTEN]",
                    sym, canonical, confidence, name, row["user_id"],
                )
                n_low_conf += 1
                continue

            try:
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
                    "FIXED       %s → %s (%.2f, %s)  user=%s",
                    sym, canonical, confidence, name, row["user_id"],
                )
                n_fixed += 1
            except Exception as e:
                log.warning("backfill: update failed id=%s: %s", row["id"], e)
        try:
            conn.commit()
        except Exception:
            pass

    log.info(
        "backfill: done — fixed=%d low_conf=%d unresolved=%d unchanged=%d",
        n_fixed, n_low_conf, n_unresolved, n_unchanged,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

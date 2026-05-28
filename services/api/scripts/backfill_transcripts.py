"""Phase 6.1f one-off backfill: extract earnings-call transcript signals
for the last N quarters per symbol (default 8).

Today the daily `job_transcripts_refresh` only fetches the most recent
quarter. The Phase 6.1f assumptions_researcher rule needs ≥2 quarters
of history to detect "durable_raise" / "durable_cut" patterns. B3.a
(guidance_consistency_engine) needs ≥8 quarters of history to score
systematic over-promise / sandbag patterns. This script walks back N
quarters per symbol via API Ninjas (Developer tier), calls the existing
`extract_transcript_signals(symbol, year, quarter)` for each missing
quarter, and writes to `earnings_transcript_signals`.

Idempotent: skips (symbol, quarter_label) rows that already exist.

Usage (from services/api with venv activated):
    PYTHONPATH=. python -m scripts.backfill_transcripts --eligible-only --n-quarters 8
    PYTHONPATH=. python -m scripts.backfill_transcripts --eligible-only --n-quarters 12
    PYTHONPATH=. python -m scripts.backfill_transcripts --symbols AAPL,MSFT,UBER --n-quarters 12
    PYTHONPATH=. python -m scripts.backfill_transcripts --eligible-only --dry-run

Cost (B3.a deeper backfill):
  Haiku: ~$0.002/quarter × ~150 symbols × ~7 new quarters ≈ $2.10 one-time
  (or ~$0.002 × 200 symbols × 12 quarters ≈ $4.80 for the full 12Q max).
  API Ninjas: covered by Developer tier ($39/mo), 100k/mo cap unbroken
  (12Q × 200 syms = 2,400 calls << 100k).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time

# Load .env BEFORE app imports.
# Note: we OVERRIDE empty env vars (not just unset ones) — shell scopes
# routinely export keys as empty strings on `set -a; source .env` when
# the .env contains URL params with `&` (NEON_CONN_STR's
# channel_binding=require trips this). os.environ.setdefault would leave
# the empty value in place, making downstream extraction silently fail
# with "ANTHROPIC_API_KEY not set". Force-override when the existing
# value is unset OR empty string.
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            _key = _k.strip()
            _val = _v.strip().strip("'").strip('"').split(" #")[0].strip()
            # Override only when the existing value is missing or empty.
            if not os.environ.get(_key):
                os.environ[_key] = _val

from sqlalchemy import text  # noqa: E402

log = logging.getLogger("backfill_transcripts")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)


def _quarter_label(year: int, quarter: int) -> str:
    return f"{year}Q{quarter}"


def _existing_quarters(conn, symbol: str) -> set[str]:
    """Return the set of (symbol, quarter_label) rows already present."""
    rows = conn.execute(text(
        "SELECT quarter_label FROM earnings_transcript_signals WHERE symbol = :s"
    ), {"s": symbol}).fetchall()
    return {str(r[0]) for r in rows}


def _list_targets(conn, eligible_only: bool, symbols: list[str] | None, limit: int) -> list[str]:
    """Resolve the symbol universe to backfill."""
    if symbols:
        return [s.strip().upper() for s in symbols if s.strip()][:limit]
    if eligible_only:
        from app.engines.analysis_eligibility import get_analysis_eligible_symbols
        syms = list(get_analysis_eligible_symbols(region="us"))
        return syms[:limit]
    # Fall back to screen_results distinct symbols
    rows = conn.execute(text(
        "SELECT DISTINCT symbol FROM screen_results WHERE symbol IS NOT NULL LIMIT :lim"
    ), {"lim": limit}).fetchall()
    return [str(r[0]).upper() for r in rows if r[0]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill historical transcript signals.")
    grp = parser.add_mutually_exclusive_group()
    grp.add_argument("--eligible-only", action="store_true",
                     help="Only process symbols in the analysis-eligibility universe.")
    grp.add_argument("--symbols", type=str, default=None,
                     help="Comma-separated symbol list (overrides --eligible-only).")
    parser.add_argument("--limit", type=int, default=150,
                        help="Max symbols to process (default 150).")
    parser.add_argument("--n-quarters", type=int, default=8,
                        help="Quarters per symbol to backfill (default 8 — was 4 pre-B3.a; "
                             "consistency scoring wants 8-12 for stable credibility bands).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Walk the universe and report what WOULD be fetched, no writes.")
    args = parser.parse_args(argv)

    syms_arg: list[str] | None = None
    if args.symbols:
        syms_arg = [s for s in args.symbols.split(",") if s.strip()]

    from app.db import get_engine
    from app.providers.api_ninjas import get_recent_transcripts
    from app.engines.transcript_extraction import (
        extract_transcript_signals, TRANSCRIPTS_ENABLED,
    )

    if not TRANSCRIPTS_ENABLED:
        log.error("TRANSCRIPTS_ENABLED is off — set it before running this script.")
        return 1

    eng = get_engine()
    with eng.connect() as conn:
        targets = _list_targets(conn, args.eligible_only, syms_arg, args.limit)

    log.info(
        "Backfill scope: %d symbols, n_quarters=%d, dry_run=%s",
        len(targets), args.n_quarters, args.dry_run,
    )

    n_symbols_processed = 0
    n_quarters_extracted = 0
    n_quarters_skipped = 0
    n_quarters_failed = 0
    n_no_transcript = 0
    t0 = time.time()

    for sym in targets:
        sym_t0 = time.time()
        try:
            with eng.connect() as conn:
                existing = _existing_quarters(conn, sym)

            recent = get_recent_transcripts(sym, n_quarters=args.n_quarters)
            if not recent:
                log.info("[%s] no transcripts available from API Ninjas", sym)
                n_no_transcript += 1
                continue

            sym_extracted = 0
            sym_skipped = 0
            sym_failed = 0

            for t in recent:
                yr = int(t.get("year") or 0)
                q = int(t.get("quarter") or 0)
                if not yr or not q:
                    continue
                ql = _quarter_label(yr, q)
                if ql in existing:
                    sym_skipped += 1
                    continue

                if args.dry_run:
                    log.info("[%s] would extract %s (dry-run)", sym, ql)
                    sym_extracted += 1
                    continue

                try:
                    res = extract_transcript_signals(sym, year=yr, quarter=q)
                    if res.get("ok") and res.get("persisted"):
                        sym_extracted += 1
                        log.info("[%s] extracted %s", sym, ql)
                    else:
                        sym_failed += 1
                        log.warning(
                            "[%s] extraction skipped %s: %s",
                            sym, ql, res.get("reason"),
                        )
                except Exception as e:
                    sym_failed += 1
                    log.warning("[%s] extraction error %s: %s", sym, ql, e)

            n_symbols_processed += 1
            n_quarters_extracted += sym_extracted
            n_quarters_skipped += sym_skipped
            n_quarters_failed += sym_failed

            log.info(
                "[%s] done: extracted=%d, skipped(idempotent)=%d, failed=%d, %.1fs",
                sym, sym_extracted, sym_skipped, sym_failed, time.time() - sym_t0,
            )
        except Exception as e:
            log.exception("[%s] symbol-level failure: %s", sym, e)

    elapsed = time.time() - t0
    log.info(
        "BACKFILL COMPLETE: symbols=%d, quarters_extracted=%d, "
        "skipped=%d, failed=%d, no_transcript=%d, elapsed=%.1fs",
        n_symbols_processed, n_quarters_extracted,
        n_quarters_skipped, n_quarters_failed, n_no_transcript, elapsed,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

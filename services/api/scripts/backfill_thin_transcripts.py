"""Backfill thin/empty earnings_transcript_signals rows by re-running extraction.

Mirrors backfill_thin_risks.py / backfill_thin_opportunities.py — identifies rows
where qna_concerns + secular_narrative + raised_topics + analyst_endorsements are
all empty AND summary is empty, then re-runs extract_transcript_signals() per row.

Quarter label is parsed from the existing row (e.g., "2026Q3" -> year=2026, quarter=3)
so the API Ninjas fetch targets the same call.

Cost: ~$0.02 per Haiku call x N candidates. Run sequentially.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time

os.environ.setdefault("TRANSCRIPTS_ENABLED", "1")

from sqlalchemy import text  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.engines.transcript_extraction import extract_transcript_signals  # noqa: E402

QL_RE = re.compile(r"^(\d{4})Q([1-4])$")


def find_thin_rows() -> list[tuple[str, str]]:
    """Return list of (symbol, quarter_label) where content is empty."""
    eng = get_engine()
    sql = """
        SELECT symbol, quarter_label
        FROM earnings_transcript_signals
        WHERE jsonb_array_length(COALESCE(qna_concerns, '[]'::jsonb)) = 0
          AND jsonb_array_length(COALESCE(secular_narrative, '[]'::jsonb)) = 0
          AND jsonb_array_length(COALESCE(raised_topics, '[]'::jsonb)) = 0
          AND jsonb_array_length(COALESCE(analyst_endorsements, '[]'::jsonb)) = 0
          AND LENGTH(COALESCE(summary, '')) = 0
        ORDER BY symbol, quarter_label DESC
    """
    with eng.connect() as conn:
        rows = conn.execute(text(sql)).fetchall()
    return [(r[0], r[1]) for r in rows]


def parse_ql(ql: str) -> tuple[int, int] | None:
    m = QL_RE.match((ql or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def content_total(symbol: str, ql: str) -> int:
    """Re-read the row and count total items across content arrays."""
    eng = get_engine()
    sql = """
        SELECT
          jsonb_array_length(COALESCE(qna_concerns, '[]'::jsonb))
            + jsonb_array_length(COALESCE(secular_narrative, '[]'::jsonb))
            + jsonb_array_length(COALESCE(raised_topics, '[]'::jsonb))
            + jsonb_array_length(COALESCE(analyst_endorsements, '[]'::jsonb))
            + CASE WHEN LENGTH(COALESCE(summary, '')) > 0 THEN 1 ELSE 0 END AS total
        FROM earnings_transcript_signals
        WHERE symbol = :sym AND quarter_label = :ql
    """
    with eng.connect() as conn:
        row = conn.execute(text(sql), {"sym": symbol, "ql": ql}).fetchone()
    return int(row[0]) if row else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--symbols", type=str, default=None,
                        help="Comma-separated symbols to restrict to.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    candidates = find_thin_rows()
    if args.symbols:
        wanted = {s.strip().upper() for s in args.symbols.split(",") if s.strip()}
        candidates = [(s, q) for s, q in candidates if s in wanted]
    if args.limit:
        candidates = candidates[: args.limit]

    print(f"Found {len(candidates)} empty transcript rows.")
    if args.dry_run:
        for sym, ql in candidates:
            print(f"  {sym} {ql}")
        return 0
    if not candidates:
        return 0

    summary = {
        "total": len(candidates),
        "improved": 0, "still_empty": 0,
        "bad_label": 0, "errors": 0, "skipped": 0,
    }
    t0 = time.time()
    for i, (sym, ql) in enumerate(candidates, 1):
        parsed = parse_ql(ql)
        if not parsed:
            print(f"[{i}/{len(candidates)}] {sym} {ql}: BAD label")
            summary["bad_label"] += 1
            continue
        yr, q = parsed
        print(f"[{i}/{len(candidates)}] {sym} {ql} ...", end=" ", flush=True)
        # Haiku can return only 1 of 7 fields under sampling variance even
        # when all are marked `required` — retry up to 3 times until the
        # row has non-empty content arrays. Each retry is a fresh API call;
        # the row is upserted, so the best run wins.
        last_reason = None
        last_err = None
        attempts = 0
        for attempt in range(3):
            attempts = attempt + 1
            try:
                result = extract_transcript_signals(sym, year=yr, quarter=q)
            except Exception as e:
                last_err = e
                continue
            if not result.get("ok"):
                last_reason = result.get("reason", "unknown")
                # Don't retry hard failures (no_transcript / transcript_too_short)
                if last_reason in ("no_transcript", "transcript_too_short", "flag_off"):
                    break
                continue
            after_n = content_total(sym, ql)
            if after_n > 0:
                break
        else:
            after_n = content_total(sym, ql)

        if last_err and attempts == 3 and not (result and result.get("ok")):
            print(f"ERROR: {last_err}")
            summary["errors"] += 1
            continue
        if not (result and result.get("ok")):
            print(f"skipped ({last_reason})")
            summary["skipped"] += 1
            continue

        after_n = content_total(sym, ql)
        if after_n > 0:
            summary["improved"] += 1
            tag = f"IMPROVED ({after_n} items, {attempts} tries)"
        else:
            summary["still_empty"] += 1
            tag = f"still empty ({attempts} tries)"
        print(tag)

    elapsed = time.time() - t0
    print()
    print(f"=== Backfill summary ({elapsed:.0f}s) ===")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

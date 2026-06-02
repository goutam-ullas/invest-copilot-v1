"""One-off cleanup — strip raw HTML/entities from already-stored
news_articles_raw rows.

Background: RSS/news ingesters historically stored feed titles/descriptions
raw, so ~78.5k rows carry HTML in body_excerpt (Google News `<a href=…>`
blocks, GlobeNewswire `<p>` bodies, `&nbsp;`/`&amp;` entities) and ~50 in
headline. The ingesters now strip at the source (news_sources/*.py) and the
read paths strip defensively, but the stored data is still dirty. This
script cleans it in place.

Strategy:
  - Scan rows whose headline/body_excerpt LIKE a tag (`%<%>%`) or an
    entity (`%&%;%`) — a coarse prefilter (an index-free seq scan, but
    bounded by --limit / batched by id).
  - Recompute the stripped value with the SAME `strip_html` helper the
    ingesters use, so stored == rendered.
  - UPDATE only rows whose value actually changed (idempotent — a second
    run is a no-op; plain-text rows that merely contain `&` are skipped).

NOT destructive beyond the HTML strip: headline is NOT NULL, so if a
stripped headline would be empty (pathological — markup-only title) the
row is left untouched and counted as `skipped_empty`.

Usage (run on the Fly machine where DB access is configured):
    PYTHONPATH=. python -m scripts.clean_news_html --dry-run
    PYTHONPATH=. python -m scripts.clean_news_html --dry-run --limit 20
    PYTHONPATH=. python -m scripts.clean_news_html              # apply
    PYTHONPATH=. python -m scripts.clean_news_html --limit 1000 # apply, capped

Verify on a LULU row first with --dry-run --sample-like LULU.

Cost: $0 (DB only, no LLM / no network).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time

# Load .env BEFORE app imports (matches backfill_calendar.py pattern).
_env_path = os.path.join(os.path.dirname(__file__), "..", "..", ".env")
if os.path.exists(_env_path):
    with open(_env_path) as f:
        for _line in f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(
                _k.strip(),
                _v.strip().strip("'").strip('"').split(" #")[0].strip(),
            )

from sqlalchemy import text  # noqa: E402

log = logging.getLogger("clean_news_html")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

# Coarse candidate prefilter: ANY `<` (a complete `<…>` tag OR a truncated
# unclosed `<a href="…` with no closing `>` — Google News excerpts capped
# mid-tag) or an entity (`&…;`) in either text field. We match a lone `<`
# rather than `<…>` so truncated tags aren't missed; the authoritative
# decision is still made in Python by comparing strip_html() to the stored
# value (plain-text "rev < cost" rows scan-and-skip as unchanged).
_CANDIDATE_WHERE = (
    "(headline LIKE '%<%' OR headline LIKE '%&%;%' "
    " OR body_excerpt LIKE '%<%' OR body_excerpt LIKE '%&%;%')"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Strip stored HTML from news_articles_raw rows."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Report what would change; write nothing.",
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Max candidate rows to process (default: all).",
    )
    parser.add_argument(
        "--batch", type=int, default=500,
        help="Rows per fetch/commit batch (default 500).",
    )
    parser.add_argument(
        "--sample-like", type=str, default=None,
        help="Only scan rows whose related_symbols_hint LIKE %%X%% "
             "(e.g. LULU) — handy for a targeted dry-run verify.",
    )
    parser.add_argument(
        "--show-samples", type=int, default=10,
        help="How many before/after samples to print (default 10).",
    )
    args = parser.parse_args(argv)

    from app.db import get_engine
    from app.engines.news_sources._textutil import strip_html

    where = _CANDIDATE_WHERE
    params_base: dict = {}
    if args.sample_like:
        where += " AND related_symbols_hint LIKE :hint"
        params_base["hint"] = f"%{args.sample_like.strip().upper()}%"

    eng = get_engine()

    # Total candidate count (informational).
    with eng.connect() as conn:
        total = conn.execute(
            text(f"SELECT COUNT(*) FROM news_articles_raw WHERE {where}"),
            params_base,
        ).scalar() or 0
    log.info(
        "candidate rows (coarse prefilter)=%d  mode=%s  limit=%s",
        total, "DRY-RUN" if args.dry_run else "APPLY", args.limit,
    )
    if total == 0:
        log.info("nothing to clean.")
        return 0

    t0 = time.time()
    scanned = 0
    changed = 0
    skipped_unchanged = 0
    skipped_empty = 0
    samples_shown = 0
    last_id = 0
    cap = args.limit

    while True:
        if cap is not None and scanned >= cap:
            break
        batch_size = args.batch
        if cap is not None:
            batch_size = min(batch_size, cap - scanned)
        if batch_size <= 0:
            break

        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    f"""
                    SELECT id, headline, body_excerpt
                    FROM news_articles_raw
                    WHERE {where} AND id > :last_id
                    ORDER BY id
                    LIMIT :lim
                    """
                ),
                {**params_base, "last_id": last_id, "lim": batch_size},
            ).fetchall()

            if not rows:
                break

            updates: list[dict] = []
            for rid, headline, body in rows:
                scanned += 1
                last_id = rid
                new_hl = strip_html(headline)
                new_body = strip_html(body) or None  # preserve NULL on empty
                hl_changed = new_hl != (headline or "")
                body_changed = new_body != body

                if not hl_changed and not body_changed:
                    skipped_unchanged += 1
                    continue
                # NOT NULL guard — never blank out a headline.
                if hl_changed and not new_hl:
                    skipped_empty += 1
                    continue

                if samples_shown < args.show_samples:
                    samples_shown += 1
                    log.info("─ id=%s", rid)
                    if hl_changed:
                        log.info("  headline: %r", (headline or "")[:160])
                        log.info("        ->: %r", new_hl[:160])
                    if body_changed:
                        log.info("  body:     %r", (body or "")[:160])
                        log.info("        ->: %r", (new_body or "")[:160])

                changed += 1
                updates.append({"id": rid, "hl": new_hl, "body": new_body})

            if updates and not args.dry_run:
                for u in updates:
                    conn.execute(
                        text(
                            "UPDATE news_articles_raw "
                            "SET headline = :hl, body_excerpt = :body "
                            "WHERE id = :id"
                        ),
                        u,
                    )
                conn.commit()

        if scanned % (args.batch * 10) == 0 or (cap and scanned >= cap):
            log.info(
                "progress: scanned=%d changed=%d unchanged=%d empty=%d (%.1fs)",
                scanned, changed, skipped_unchanged, skipped_empty,
                time.time() - t0,
            )

    elapsed = time.time() - t0
    log.info(
        "DONE (%s): scanned=%d changed=%d unchanged=%d skipped_empty=%d elapsed=%.1fs",
        "DRY-RUN — no writes" if args.dry_run else "applied",
        scanned, changed, skipped_unchanged, skipped_empty, elapsed,
    )
    if args.dry_run:
        log.info("re-run without --dry-run to apply the %d updates.", changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())

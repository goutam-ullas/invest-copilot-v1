from __future__ import annotations

"""Article extractor sweep job (Tier B3.c Phase 1).

Reads `news_articles_raw` rows where the upstream-captured `body_excerpt`
is too short (< 500 chars) for the Lead Analyst briefing block, fetches
each URL via `app.integrations.article_extract`, and writes the cleaned
article text back to the `full_text` column.

Bounded per run by `ARTICLE_EXTRACT_MAX_PER_RUN` (default 500) so a
weekly backlog doesn't take all worker cycles. Daily cron at 04:30 UTC
keeps the working set fresh.

Default OFF (`ARTICLE_EXTRACT_ENABLED`) until live yield is validated
against the T1 corpus. Entry points return `{"ok": bool, ...}` and
never raise.
"""

import logging
import os
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

ARTICLE_EXTRACT_ENABLED = os.getenv(
    "ARTICLE_EXTRACT_ENABLED", "0"
).lower() in ("1", "true", "yes")

# Max rows processed per run — caps wall time + bandwidth. At ~1.5s per
# URL fetch + extract (most sites), 500 = ~12 min worker time per run.
ARTICLE_EXTRACT_MAX_PER_RUN = int(
    os.getenv("ARTICLE_EXTRACT_MAX_PER_RUN", "500")
)

# Phase 3a — when the public-HTTP path returns < MIN_BODY for a URL
# whose domain matches a known-paywalled publisher (wsj.com /
# bloomberg.com), fall through to the Playwright browser_extract path
# with subscriber cookies loaded. Lower cap (browser extraction is
# ~10x slower + costlier per fetch than plain HTTP).
BROWSER_EXTRACT_ENABLED = os.getenv(
    "BROWSER_EXTRACT_ENABLED", "0"
).lower() in ("1", "true", "yes")

BROWSER_EXTRACT_MAX_PER_RUN = int(
    os.getenv("BROWSER_EXTRACT_MAX_PER_RUN", "100")
)

# Sleep between requests so we don't hammer any single publisher (most
# publishers care about req/sec, not aggregate volume).
_REQUEST_SLEEP_SECS = float(
    os.getenv("ARTICLE_EXTRACT_REQUEST_SLEEP_SECS", "0.5")
)

# Body length below which the article is considered "needs extraction".
_SHORT_BODY_THRESHOLD = int(
    os.getenv("ARTICLE_EXTRACT_SHORT_BODY_THRESHOLD", "500")
)

# Lookback window — only attempt extraction on recent rows. Avoids
# blasting older paywalled content that's already cached static.
_LOOKBACK_DAYS = int(os.getenv("ARTICLE_EXTRACT_LOOKBACK_DAYS", "7"))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _select_candidates(conn, limit: int) -> list[dict]:
    """Pick rows that need extraction: body_excerpt short AND full_text
    not yet populated AND recent enough to be worth fetching."""
    is_sqlite = conn.engine.dialect.name == "sqlite"
    if is_sqlite:
        # SQLite: published_at is stored as TEXT; compare as ISO strings.
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(days=_LOOKBACK_DAYS)).isoformat()
        rows = conn.execute(
            text(
                """
                SELECT id, url, source, publisher_domain,
                       COALESCE(LENGTH(body_excerpt), 0) AS body_len
                FROM news_articles_raw
                WHERE COALESCE(LENGTH(body_excerpt), 0) < :short
                  AND full_text IS NULL
                  AND published_at >= :cutoff
                  AND url IS NOT NULL
                  AND url <> ''
                ORDER BY published_at DESC
                LIMIT :lim
                """
            ),
            {"short": _SHORT_BODY_THRESHOLD, "cutoff": cutoff, "lim": int(limit)},
        ).fetchall()
    else:
        rows = conn.execute(
            text(
                """
                SELECT id, url, source, publisher_domain,
                       COALESCE(LENGTH(body_excerpt), 0) AS body_len
                FROM news_articles_raw
                WHERE COALESCE(LENGTH(body_excerpt), 0) < :short
                  AND full_text IS NULL
                  AND published_at::timestamp >= now() - make_interval(days => :days)
                  AND url IS NOT NULL
                  AND url <> ''
                ORDER BY published_at::timestamp DESC
                LIMIT :lim
                """
            ),
            {"short": _SHORT_BODY_THRESHOLD, "days": _LOOKBACK_DAYS, "lim": int(limit)},
        ).fetchall()
    return [
        {
            "id": r[0],
            "url": r[1],
            "source": r[2],
            "publisher_domain": r[3],
            "body_len": r[4],
        }
        for r in rows
    ]


def _write_full_text(conn, article_id: int, full_text: str) -> None:
    """Persist the extracted body to the row. Caps at 50 KB to keep
    briefing-render slack — `news_summarizer` already truncates to
    1200 chars on render, so storing more than ~50 KB has no value."""
    capped = full_text[:50_000]
    conn.execute(
        text(
            "UPDATE news_articles_raw SET full_text = :ft WHERE id = :i"
        ),
        {"ft": capped, "i": int(article_id)},
    )


def run_article_extract_refresh(
    *,
    max_per_run: Optional[int] = None,
    region: str = "us",
) -> dict:
    """Sweep job entry point. Returns counts so the scheduler / runbook
    can log + alert."""
    if not ARTICLE_EXTRACT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    cap = int(max_per_run if max_per_run is not None else ARTICLE_EXTRACT_MAX_PER_RUN)
    try:
        from ..integrations.article_extract import extract_from_url
    except Exception as e:
        log.exception("article_extractor import failed: %s", e)
        return {"ok": False, "error": f"import_failed:{e}"}

    # Phase 3a — optionally import the browser-based fallback for
    # paywalled publishers. Soft import so absence doesn't kill Phase 1.
    browser_fetch = None
    browser_publisher_for_url = None
    browser_calls_used = 0
    if BROWSER_EXTRACT_ENABLED:
        try:
            from ..integrations.browser_extract import (
                fetch as browser_fetch,
                publisher_for_url as browser_publisher_for_url,
            )
        except Exception as e:
            log.warning("browser_extract import failed: %s", e)
            browser_fetch = None

    n_seen = 0
    n_extracted = 0
    n_extracted_browser = 0
    n_short = 0
    n_failed = 0
    try:
        eng = get_engine()
        with eng.connect() as conn:
            candidates = _select_candidates(conn, cap)
            log.info(
                "article_extract: %d candidates (cap=%d, lookback=%dd)",
                len(candidates), cap, _LOOKBACK_DAYS,
            )
            for row in candidates:
                n_seen += 1
                url = row.get("url") or ""
                try:
                    out = extract_from_url(url)
                except Exception as e:
                    log.debug("article_extract extract_from_url(%s) failed: %s", url, e)
                    n_failed += 1
                    time.sleep(_REQUEST_SLEEP_SECS)
                    continue
                if not out or not out.get("full_text"):
                    # Phase 3a — fall through to browser_extract for
                    # known-paywalled publishers IF: flag enabled AND
                    # browser_extract imported cleanly AND we haven't hit
                    # the browser cap for this run.
                    browser_used = False
                    if (
                        browser_fetch is not None
                        and browser_publisher_for_url is not None
                        and browser_calls_used < BROWSER_EXTRACT_MAX_PER_RUN
                        and browser_publisher_for_url(url) is not None
                    ):
                        browser_calls_used += 1
                        try:
                            b_out = browser_fetch(url)
                        except Exception as e:
                            log.debug(
                                "browser_extract.fetch(%s) crashed: %s", url, e,
                            )
                            b_out = None
                        if b_out and b_out.get("full_text"):
                            _write_full_text(conn, row["id"], b_out["full_text"])
                            n_extracted_browser += 1
                            browser_used = True
                    if not browser_used:
                        n_short += 1
                    time.sleep(_REQUEST_SLEEP_SECS)
                    continue
                _write_full_text(conn, row["id"], out["full_text"])
                n_extracted += 1
                time.sleep(_REQUEST_SLEEP_SECS)
            conn.commit()
        log.info(
            "article_extract done: seen=%d extracted=%d "
            "extracted_browser=%d short=%d failed=%d",
            n_seen, n_extracted, n_extracted_browser, n_short, n_failed,
        )
        return {
            "ok": True,
            "seen": n_seen,
            "extracted": n_extracted,
            "extracted_browser": n_extracted_browser,
            "short": n_short,
            "failed": n_failed,
            "as_of": _now_iso(),
        }
    except Exception as e:
        log.exception("run_article_extract_refresh failed: %s", e)
        return {"ok": False, "error": str(e)}

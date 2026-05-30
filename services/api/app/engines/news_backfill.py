"""Historical news backfill — fill the chart's news markers for dates older than
the forward-only ingestion pipeline (news_articles_raw starts ~2026-05-20).

Fetches per-symbol historical news from Polygon (date-windowed, paginated by
month) into `news_articles_raw` (idempotent via url_hash), with a per-symbol
freshness marker so it runs once. Classification (materiality/severity + symbol
links) is left to the existing classifier — call drain_classification() to flush
the pending queue, or rely on the `job_news_classify` cron.

Engine contract: entry points return {"ok": bool, ...}, never raise.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from .news_sources.polygon_news import fetch_polygon_news
from .news_ingestion import _persist_articles
from .symbol_priority import is_fresh, mark_refreshed

log = logging.getLogger(__name__)

NEWS_BACKFILL_ENABLED = os.getenv("NEWS_BACKFILL_ENABLED", "1").lower() in ("1", "true", "yes")
_TTL_DAYS = float(os.getenv("NEWS_BACKFILL_TTL_DAYS", "30"))
_WIN_DAYS = int(os.getenv("NEWS_BACKFILL_WINDOW_DAYS", "30"))
_PER_WIN_LIMIT = int(os.getenv("NEWS_BACKFILL_PER_WINDOW_LIMIT", "1000"))
_DEFAULT_YEARS = float(os.getenv("NEWS_BACKFILL_YEARS", "2"))
_SOURCE = "news_backfill"   # data_freshness marker key


def ensure_symbol_news(symbol: str, region: str = "us", years: float | None = None,
                       classify: bool = False, force: bool = False) -> dict:
    """Backfill historical Polygon news for `symbol` over the last `years`.

    Idempotent (url_hash dedup) + a per-symbol freshness marker (skips if
    backfilled within TTL). When `classify` is set, also drains the pending
    classification queue afterward. Returns {ok, fetched, written, classified}
    or {ok, skipped}. Never raises.
    """
    if not NEWS_BACKFILL_ENABLED:
        return {"ok": True, "skipped": "disabled"}
    sym = (symbol or "").strip().upper()
    if not sym:
        return {"ok": True, "skipped": "no_symbol"}
    if not force and is_fresh(sym, _SOURCE, max_age_hours=_TTL_DAYS * 24, region=region):
        return {"ok": True, "skipped": "fresh", "symbol": sym}
    try:
        yrs = float(years if years is not None else _DEFAULT_YEARS)
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=int(yrs * 365))
        win = timedelta(days=_WIN_DAYS)

        rows: list[dict] = []
        cur = start
        while cur < now:
            we = min(cur + win, now)
            res = fetch_polygon_news(since=cur, until=we, symbols=[sym], limit=_PER_WIN_LIMIT)
            if isinstance(res, dict):
                rows.extend(res.get("rows") or [])
            cur = we

        written = 0
        if rows:
            pr = _persist_articles(rows)
            written = int(pr.get("written") or 0)

        classified = 0
        if classify:
            # Targeted drain (this symbol's pending rows only) is cheap even when
            # `written == 0` — a prior backfill may have left rows un-classified.
            classified = drain_classification(symbol=sym).get("classified", 0)

        mark_refreshed(sym, _SOURCE, region=region)
        log.info("news_backfill(%s): fetched=%d written=%d classified=%d", sym, len(rows), written, classified)
        return {"ok": True, "symbol": sym, "fetched": len(rows), "written": written, "classified": classified}
    except Exception as e:
        log.exception("ensure_symbol_news(%s) failed: %s", sym, e)
        return {"ok": False, "error": str(e), "symbol": sym}


def drain_classification(max_batches: int = 60, symbol: str | None = None) -> dict:
    """Flush the `pending` classification backlog (A0). Runs the existing
    classifier in batches until the queue is empty or no progress / budget hit.
    Budget-capped internally by NEWS_CLASSIFIER_QUARTERLY_BUDGET_USD.

    When `symbol` is given, only that ticker's pending rows are classified —
    used by the per-symbol historical backfill so the budget isn't spent on the
    newest-first global firehose before reaching the symbol's older articles."""
    try:
        from .news_classifier import run_news_classification
    except Exception as e:
        return {"ok": False, "error": f"classifier import failed: {e}", "classified": 0}
    total = 0
    for _ in range(max(1, max_batches)):
        try:
            r = run_news_classification(symbol=symbol) or {}
        except Exception as e:
            log.warning("news_backfill: classify batch failed: %s", e)
            break
        done = int(r.get("processed") or r.get("classified") or r.get("count") or 0)
        total += done
        # stop when a batch did nothing (queue drained) or budget halted it
        if done == 0 or r.get("budget_exhausted") or r.get("stopped"):
            break
    return {"ok": True, "classified": total}

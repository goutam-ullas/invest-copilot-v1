# app/db.py
from __future__ import annotations

import os
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from .core.config import settings


def _sanitize_neon_url(url: str) -> str:
    """
    Neon pooler/pgbouncer endpoints can reject startup parameters like:
      options = -csearch_path=...
    So we strip any 'options=' query param from the URL to avoid crashes.

    If you truly need search_path, set it per-session with SQL after connect
    (or just qualify tables with public.<table>).
    """
    if not url:
        return url

    # Very small safe parser without extra deps
    if "options=" not in url:
        return url

    base, _, qs = url.partition("?")
    if not qs:
        return url

    kept = []
    for part in qs.split("&"):
        if not part.startswith("options="):
            kept.append(part)
    return base + ("?" + "&".join(kept) if kept else "")


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    url = _sanitize_neon_url(settings.NEON_CONN_STR)

    # Basic, stable SQLAlchemy engine config for Fly + Neon.
    #   pool_pre_ping=False — saves 100-150ms per pool checkout vs the
    #     pre-ping `SELECT 1` round-trip. We pay for that perf with
    #     occasional `SSL connection has been closed unexpectedly`
    #     errors when Neon kills idle connections, BUT we mitigate
    #     those via the keepalive args + a more aggressive recycle.
    #   pool_recycle=180 — proactively close + reopen connections after
    #     3 minutes (was 5). Neon's serverless pooler tends to drop
    #     idle connections around the 5-10 min mark; recycling under
    #     the floor avoids the SSL drop in the first place.
    #   connect_args.keepalives — TCP keepalives (psycopg2 only) so
    #     the OS keeps the connection alive even when SQLAlchemy isn't
    #     issuing queries. Canonical fix for Neon SSL drops on
    #     long-running batch queries (recommendation_backtest_offline
    #     scrolling evaluation_outcomes_pit, calibrate_assumptions
    #     sweeping the active universe, etc.). Skipped for sqlite tests.
    kwargs: dict = {"pool_pre_ping": False, "pool_recycle": 180}
    if not url.startswith("sqlite"):
        # Connection pool sizing. The default QueuePool (size=5, overflow=10
        # = 15 max) is too small for the scheduler process: APScheduler runs
        # up to ~10 cron jobs concurrently and several fan out across the
        # whole universe (filing_sentiment, news, regulatory, alt_demand),
        # so the 15-connection ceiling is hit and checkouts time out
        # ("QueuePool limit ... reached") — which also starves customer HTTP
        # reads sharing the same pool. Neon's pooled endpoint (pgbouncer)
        # comfortably handles far more, so give a larger, env-tunable pool.
        # pool_timeout is bounded so a starved checkout fails fast instead of
        # blocking 30s. All knobs overridable via env without a redeploy.
        kwargs["pool_size"] = int(os.getenv("DB_POOL_SIZE", "20"))
        kwargs["max_overflow"] = int(os.getenv("DB_MAX_OVERFLOW", "40"))
        kwargs["pool_timeout"] = float(os.getenv("DB_POOL_TIMEOUT", "10"))
        kwargs["connect_args"] = {
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 5,
        }
    eng = create_engine(url, **kwargs)
    return eng
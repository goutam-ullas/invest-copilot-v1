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

    # Basic, stable SQLAlchemy engine config for Fly
    # pool_pre_ping disabled — saves 100-150ms per connection (geographic round-trip).
    # pool_recycle=300 handles stale connections; rare disconnects caught by callers.
    eng = create_engine(
        url,
        pool_pre_ping=False,
        pool_recycle=300,
    )
    return eng
from __future__ import annotations

"""
Short-seller / activist-research feed integration (Tier B1.a).

Thin RSS / Substack fetcher with a curated feed registry. Each entry returns
flat dicts ready for the engine to symbol-match + persist.

Every function returns lists / None and never raises. Called by the daily
short-seller refresh job (sector-agnostic — short sellers target any name),
NOT per analysis. For the LA briefing the cached row is read.

Substack feeds are particularly reliable (every Substack publishes /feed).
Independent publisher websites may break their RSS over time, so the engine
must degrade gracefully on 404 / network error per-feed.
"""

import datetime as _dt
import logging
import os
from typing import Any

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("SHORT_SELLER_TIMEOUT_SECONDS", "10"))
_UA = {"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"}


# Curated feed registry. Each entry: (firm_name, feed_url).
#
# Selection criteria:
#   - Track record of moving stocks 20%+ on report publication
#   - Public, free, RSS-or-Substack accessible
#   - Active (publishes more than once per year)
#
# Add or remove via env var `SHORT_SELLER_EXTRA_FEEDS` (comma-separated
# `firm|url` pairs) without touching this list.
_DEFAULT_FEEDS: list[tuple[str, str]] = [
    ("Hindenburg Research", "https://hindenburgresearch.com/feed/"),
    ("Muddy Waters Research", "https://www.muddywatersresearch.com/feed"),
    ("Kerrisdale Capital", "https://kerrisdalecap.com/feed/"),
    ("Citron Research", "https://citronresearch.com/feed/"),
    ("Spruce Point Capital", "https://www.sprucepointcap.com/feed"),
    # Substack feeds (most reliable)
    ("Bear Cave", "https://thebearcave.substack.com/feed"),
    ("Friendly Bear Research", "https://friendlybearresearch.substack.com/feed"),
    ("Plain Sight", "https://plainsightresearch.substack.com/feed"),
    ("Bonitas Research", "https://bonitasresearch.com/feed/"),
    ("Wolfpack Research", "https://wolfpackresearch.com/feed/"),
]


def _resolve_feed_registry() -> list[tuple[str, str]]:
    """Default registry, optionally augmented with `SHORT_SELLER_EXTRA_FEEDS`."""
    feeds = list(_DEFAULT_FEEDS)
    extra = os.getenv("SHORT_SELLER_EXTRA_FEEDS") or ""
    for raw in extra.split(","):
        raw = raw.strip()
        if not raw or "|" not in raw:
            continue
        firm, url = raw.split("|", 1)
        firm = firm.strip()
        url = url.strip()
        if firm and url:
            feeds.append((firm, url))
    return feeds


def _parse_pubdate(entry: Any) -> _dt.datetime | None:
    """feedparser exposes parsed dates via several possible attrs. Try in
    order; return None on failure rather than raising."""
    for attr in ("published_parsed", "updated_parsed", "created_parsed"):
        v = getattr(entry, attr, None)
        if v:
            try:
                return _dt.datetime(*v[:6], tzinfo=_dt.timezone.utc)
            except Exception:
                continue
    return None


def _entry_summary(entry: Any) -> str:
    """Extract a short summary string from a feedparser entry. Tries
    `summary`, `description`, `content[0].value` in order. HTML markup is
    NOT stripped here — the engine's symbol-extraction tolerates HTML."""
    for attr in ("summary", "description"):
        v = getattr(entry, attr, None)
        if isinstance(v, str) and v.strip():
            return v[:1200]
    content = getattr(entry, "content", None)
    if isinstance(content, list) and content:
        v = content[0].get("value") if isinstance(content[0], dict) else None
        if isinstance(v, str) and v.strip():
            return v[:1200]
    return ""


def fetch_feed(firm: str, feed_url: str) -> list[dict] | None:
    """Fetch + parse one feed, returning a list of normalized entry dicts.
    Returns None on transport failure; returns [] when the feed is reachable
    but empty.

    Normalized entry shape:
        {
          "firm": str,                     # the publishing firm
          "title": str,                    # entry title
          "url": str,                      # canonical entry URL (used as UNIQUE key)
          "published_at": datetime | None, # tz-aware UTC
          "summary": str,                  # first ~1200 chars of body
        }
    """
    try:
        # Pre-flight HEAD with a short timeout so we don't hang on dead hosts.
        # Most independent firm sites are slow; Substack is usually fast.
        r = requests.get(feed_url, headers=_UA, timeout=_TIMEOUT, allow_redirects=True)
    except requests.RequestException as e:
        log.debug("short_seller fetch failed (%s): %s", firm, e)
        return None
    if r.status_code != 200:
        log.debug("short_seller non-200 (%s): %s", firm, r.status_code)
        return None
    try:
        import feedparser
    except ImportError:
        log.warning("feedparser not installed; short-seller engine disabled")
        return None
    try:
        feed = feedparser.parse(r.content)
    except Exception as e:
        log.debug("short_seller parse failed (%s): %s", firm, e)
        return None
    out: list[dict] = []
    for entry in (feed.entries or [])[:50]:  # cap per-feed payload
        link = getattr(entry, "link", None)
        title = getattr(entry, "title", None)
        if not (link and title):
            continue
        out.append({
            "firm": firm,
            "title": title.strip()[:400],
            "url": link.strip(),
            "published_at": _parse_pubdate(entry),
            "summary": _entry_summary(entry),
        })
    return out


def fetch_all_feeds() -> list[dict]:
    """Iterate the full feed registry. Returns the concatenated list of
    entries across every feed that responded successfully. Per-feed errors
    are swallowed (logged at debug)."""
    out: list[dict] = []
    for firm, url in _resolve_feed_registry():
        entries = fetch_feed(firm, url)
        if not entries:
            continue
        out.extend(entries)
    return out

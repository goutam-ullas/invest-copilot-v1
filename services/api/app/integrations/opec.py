from __future__ import annotations

"""OPEC press-release RSS integration (Tier B3.b).

OPEC's MOMR (Monthly Oil Market Report) is a PDF — too unstructured for
deterministic parsing. Their press-release feed at
`https://www.opec.org/opec_web/en/press_room/28.htm` carries the meeting
decisions + market-report announcements as short, structured items, which
is what the LA needs for the briefing block ("OPEC+ holds production
targets" / "OPEC+ to extend voluntary cuts through 2026Q4" / etc.).

We pull the most-recent press-release item and classify its kind via simple
keyword matching:
  - production_decision: announcements about output targets / cuts / hikes
  - market_report:        MOMR release announcement (monthly cadence)
  - general:              everything else

All functions return dict | None and never raise.
"""

import datetime as _dt
import logging
import os
import re
from typing import Optional

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("OPEC_TIMEOUT_SECONDS", "10"))
_UA = {"User-Agent": "dawo-research/1.0 (+https://dawo.ai)"}

# Two candidate feed URLs — OPEC has reorganized URLs in the past so we try
# the structured RSS first, fall back to the press-room landing page.
_RSS_CANDIDATES = (
    "https://www.opec.org/opec_web/en/rss/202.htm",
    "https://www.opec.org/opec_web/en/rss/1.htm",
)
_PRESS_ROOM_URL = "https://www.opec.org/opec_web/en/press_room/28.htm"


_PRODUCTION_KEYWORDS = (
    "production", "output", "voluntary", "quota", "cut", "increase",
    "extend", "ministerial meeting", "jmmc", "declaration of cooperation",
    "production adjustment",
)
_MOMR_KEYWORDS = (
    "momr", "monthly oil market report", "oil market report",
)


def _classify(headline: str) -> str:
    h = (headline or "").lower()
    if any(k in h for k in _MOMR_KEYWORDS):
        return "market_report"
    if any(k in h for k in _PRODUCTION_KEYWORDS):
        return "production_decision"
    return "general"


def _strip_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _try_feedparser() -> Optional[dict]:
    """Try the RSS endpoints via feedparser. Returns first item dict or None."""
    try:
        import feedparser  # type: ignore
    except Exception:
        return None

    for url in _RSS_CANDIDATES:
        try:
            r = requests.get(url, headers=_UA, timeout=_TIMEOUT)
        except Exception:
            continue
        if r.status_code != 200 or not r.text:
            continue
        try:
            feed = feedparser.parse(r.text)
        except Exception:
            continue
        entries = getattr(feed, "entries", None) or []
        if not entries:
            continue
        entry = entries[0]
        headline = (getattr(entry, "title", "") or "").strip()
        link = (getattr(entry, "link", "") or "").strip()
        pub = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
        date_str: Optional[str] = None
        if pub:
            try:
                date_str = _dt.date(pub.tm_year, pub.tm_mon, pub.tm_mday).isoformat()
            except (ValueError, TypeError):
                date_str = None
        if not headline:
            continue
        return {
            "headline": headline,
            "date": date_str,
            "url": link or url,
            "kind": _classify(headline),
            "source_url": url,
        }
    return None


# Fall-back parse — scrape the press-room landing page for the latest
# headline-date pair. Used when feedparser is unavailable or both RSS URLs
# move. Brittle by design; the engine tolerates None.
_PRESS_ITEM_RE = re.compile(
    r"<a[^>]+href=\"([^\"]+)\"[^>]*>([^<]{15,200})</a>[^<]{0,200}?"
    r"(\d{1,2}\s+\w+\s+\d{4})",
    re.IGNORECASE | re.DOTALL,
)


def _try_press_room() -> Optional[dict]:
    try:
        r = requests.get(_PRESS_ROOM_URL, headers=_UA, timeout=_TIMEOUT)
    except Exception:
        return None
    if r.status_code != 200 or not r.text:
        return None
    m = _PRESS_ITEM_RE.search(r.text)
    if not m:
        return None
    link, headline, date_raw = m.group(1), m.group(2), m.group(3)
    headline = _strip_html(headline)
    if not headline:
        return None
    return {
        "headline": headline,
        "date": _normalize_date(date_raw),
        "url": link if link.startswith("http") else f"https://www.opec.org{link}",
        "kind": _classify(headline),
        "source_url": _PRESS_ROOM_URL,
    }


_MONTH_MAP = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}


def _normalize_date(raw: str) -> Optional[str]:
    if not raw:
        return None
    parts = raw.split()
    if len(parts) != 3:
        return None
    try:
        day = int(parts[0])
        mon = _MONTH_MAP[parts[1].lower()]
        yr = int(parts[2])
        return _dt.date(yr, mon, day).isoformat()
    except (ValueError, KeyError):
        return None


def fetch_latest_opec_release() -> Optional[dict]:
    """Return the most-recent OPEC press release (headline + date + url +
    classified kind). Tries RSS first, then a press-room scrape fallback.
    Returns None when both paths fail. Never raises.

    Shape: {"headline": str, "date": "YYYY-MM-DD"|None, "url": str,
            "kind": "production_decision"|"market_report"|"general",
            "source_url": str}
    """
    out = _try_feedparser()
    if out:
        return out
    return _try_press_room()

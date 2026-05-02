# app/engines/industry_sources/industry_assoc_rss.py
"""Industry-association RSS reader.

Maps an industry association key (SEMI, AHA, CTIA, ABA, PhRMA, ...)
to its public RSS / news feed URL and parses the most recent items.

Used as grounding evidence in industry_outlook synthesis.

Implementation note: we use stdlib `xml.etree.ElementTree` so no extra
dependency. RSS 2.0 and Atom feeds both supported.
"""
from __future__ import annotations

import logging
import os
import xml.etree.ElementTree as ET
from datetime import date
from typing import Any

import requests

log = logging.getLogger(__name__)


# Canonical association → public RSS feed URL.
_ASSOC_FEEDS: dict[str, str] = {
    "SEMI": os.getenv("ASSOC_FEED_SEMI", "https://www.semi.org/en/news-rss.xml"),
    "AHA": os.getenv("ASSOC_FEED_AHA", "https://www.aha.org/rss.xml"),
    "CTIA": os.getenv("ASSOC_FEED_CTIA", "https://www.ctia.org/rss/news.xml"),
    "ABA": os.getenv("ASSOC_FEED_ABA", "https://www.aba.com/rss/news"),
    "PhRMA": os.getenv("ASSOC_FEED_PHRMA", "https://www.phrma.org/news/rss"),
    "AISC": os.getenv("ASSOC_FEED_AISC", "https://www.aisc.org/rss"),
    "NAR": os.getenv("ASSOC_FEED_NAR", "https://www.nar.realtor/news/rss"),
}


def fetch(
    association_key: str,
    *,
    max_items: int = 5,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Fetch the top N items from an association's public RSS feed.

    Returns:
        {"ok": bool, "association": str, "url": str,
         "items": [{"title", "link", "summary", "published"}],
         "reason": str}
    """
    url = _ASSOC_FEEDS.get(association_key)
    if not url:
        return {
            "ok": False,
            "association": association_key,
            "url": "",
            "items": [],
            "reason": f"unknown_association:{association_key}",
        }

    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": "dawo-industry-outlook/0.1"})
    except Exception as e:
        log.warning("assoc_rss %s fetch failed: %s", association_key, e)
        return {"ok": False, "association": association_key, "url": url, "items": [], "reason": str(e)}

    if resp.status_code != 200:
        return {
            "ok": False,
            "association": association_key,
            "url": url,
            "items": [],
            "reason": f"http_{resp.status_code}",
        }

    items = _parse_feed(resp.content, max_items=max_items)
    return {
        "ok": True,
        "association": association_key,
        "url": url,
        "items": items,
        "reason": "",
    }


def _parse_feed(body: bytes, *, max_items: int) -> list[dict[str, Any]]:
    """Parse RSS 2.0 OR Atom into a uniform list."""
    try:
        root = ET.fromstring(body)
    except Exception as e:
        log.debug("assoc_rss parse failed: %s", e)
        return []

    out: list[dict[str, Any]] = []
    # RSS 2.0: <rss><channel><item>...</item></channel></rss>
    items = root.findall(".//item")
    if items:
        for it in items[:max_items]:
            out.append({
                "title": (it.findtext("title") or "").strip(),
                "link": (it.findtext("link") or "").strip(),
                "summary": _strip_text(it.findtext("description") or ""),
                "published": (it.findtext("pubDate") or "").strip() or date.today().isoformat(),
            })
        return out

    # Atom: <feed><entry>...</entry></feed>
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    entries = root.findall("atom:entry", ns) or root.findall(".//entry")
    for ent in entries[:max_items]:
        link_el = ent.find("atom:link", ns) or ent.find("link")
        link = ""
        if link_el is not None:
            link = link_el.get("href") or (link_el.text or "")
        out.append({
            "title": _findtext_ns(ent, ["atom:title", "title"], ns).strip(),
            "link": (link or "").strip(),
            "summary": _strip_text(_findtext_ns(ent, ["atom:summary", "summary", "atom:content", "content"], ns)),
            "published": _findtext_ns(ent, ["atom:updated", "updated", "atom:published", "published"], ns).strip() or date.today().isoformat(),
        })
    return out


def _findtext_ns(el, paths: list[str], ns: dict[str, str]) -> str:
    for p in paths:
        try:
            v = el.findtext(p, namespaces=ns) if ":" in p else el.findtext(p)
        except Exception:
            v = None
        if v:
            return v
    return ""


def _strip_text(s: str, *, max_chars: int = 400) -> str:
    s = (s or "").strip()
    # Light HTML strip — we don't ship a parser, just collapse tags.
    out: list[str] = []
    in_tag = False
    for ch in s:
        if ch == "<":
            in_tag = True
            continue
        if ch == ">":
            in_tag = False
            continue
        if not in_tag:
            out.append(ch)
    cleaned = "".join(out).strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[: max_chars - 1] + "…"
    return cleaned

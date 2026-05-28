from __future__ import annotations

"""Article-text extraction wrapper (Tier B3.c Phase 1).

Thin shim over `trafilatura` (industry-standard, MIT-licensed Python
library) for second-pass body extraction from article URLs. Used when
the upstream news-ingestion path captured only a short body_excerpt
(< 500 chars) and we want to fetch the actual article body to feed the
Lead Analyst briefing.

Strategy:
  1. HTTP GET the URL with the standard dawo User-Agent + 10s timeout
     (matches baker_hughes / opec patterns). Cap response at 5 MB to
     avoid weird payload sizes.
  2. Hand the raw HTML to trafilatura, which strips boilerplate +
     extracts the main article body.
  3. If trafilatura returns at least `min_chars` (default 500), return
     the cleaned text. Otherwise return None — short extracts indicate
     either a paywall wall, a JS-rendered SPA we can't reach with plain
     HTTP, or a parse failure.

All functions return dict | None. Never raise. The engine layer is
responsible for orchestration + persistence.

Backwards path: if `trafilatura` is unavailable at import time (CI
environment, etc.), the module degrades to a minimal BeautifulSoup
heuristic that strips script/style and extracts `<article>` /
`<p>` text. This keeps tests + linting green even without the heavier
optional dependency.
"""

import logging
import os
import re
from typing import Optional

import requests

log = logging.getLogger(__name__)

_TIMEOUT = float(os.getenv("ARTICLE_EXTRACT_TIMEOUT_SECONDS", "10"))
_MAX_BYTES = int(os.getenv("ARTICLE_EXTRACT_MAX_BYTES", str(5 * 1024 * 1024)))  # 5 MB cap
_UA = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "dawo-research/1.0 (+https://dawo.ai)"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

# Min chars below which we treat the extract as unusable (paywall wall,
# parse failure, JS-rendered SPA, etc.).
_MIN_EXTRACT_CHARS = int(os.getenv("ARTICLE_EXTRACT_MIN_CHARS", "500"))


def _try_trafilatura(html: str) -> Optional[str]:
    """Use trafilatura if available; return cleaned text or None."""
    try:
        import trafilatura  # type: ignore
    except ImportError:
        return None
    try:
        # `favor_recall=True` extracts a bit more aggressively; we'd
        # rather have a longer extract with some boilerplate than miss
        # the body entirely. `include_comments=False` strips comment
        # sections (they're rarely useful + can be huge).
        out = trafilatura.extract(
            html,
            favor_recall=True,
            include_comments=False,
            include_tables=False,
            no_fallback=False,
        )
        return out if out else None
    except Exception as e:
        log.debug("trafilatura.extract failed: %s", e)
        return None


def _try_bs4_fallback(html: str) -> Optional[str]:
    """Minimal BeautifulSoup-based extractor for CI / when trafilatura
    isn't available. Strips script/style, extracts text from <article>
    if present, else falls back to concatenated <p> tags.
    """
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return None
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        try:
            soup = BeautifulSoup(html, "html.parser")
        except Exception:
            return None
    # Strip non-content tags
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "aside"]):
        tag.decompose()
    # Prefer <article> or [role=article]; fall back to <main>; finally all <p>
    body_node = (
        soup.find("article")
        or soup.find(attrs={"role": "article"})
        or soup.find("main")
        or soup.body
    )
    if body_node is None:
        return None
    paras = body_node.find_all("p")
    if not paras:
        # Last-ditch: full text
        text = body_node.get_text(separator="\n").strip()
    else:
        text = "\n".join(p.get_text().strip() for p in paras if p.get_text().strip())
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text or None


def extract_from_html(
    html: str,
    *,
    min_chars: int = _MIN_EXTRACT_CHARS,
) -> Optional[dict]:
    """Extract article body from raw HTML. Returns
    `{"full_text": str, "char_count": int, "extractor": str}` or None
    when the result is too short to be useful.

    Public for testing — the engine layer also calls this directly when
    it already has the HTML in hand.
    """
    if not html or len(html) < 200:
        return None
    text = _try_trafilatura(html)
    extractor = "trafilatura"
    if not text or len(text) < min_chars:
        # Try fallback only if trafilatura missed; some sites render the
        # article body inside non-standard wrappers BeautifulSoup catches.
        fb = _try_bs4_fallback(html)
        if fb and len(fb) > (len(text or "")):
            text = fb
            extractor = "bs4_fallback"
    if not text or len(text) < min_chars:
        return None
    # Light cleanup — collapse whitespace, drop leading/trailing space
    text = re.sub(r"[ \t]+", " ", text).strip()
    return {
        "full_text": text,
        "char_count": len(text),
        "extractor": extractor,
    }


def extract_from_url(
    url: str,
    *,
    min_chars: int = _MIN_EXTRACT_CHARS,
) -> Optional[dict]:
    """Fetch the URL + extract its body. Returns the same shape as
    `extract_from_html`, plus `"source_url": url` for caller traceability.

    Returns None on any transport failure, non-200 response, oversized
    payload, or extract below `min_chars`. Never raises.
    """
    if not url or not isinstance(url, str):
        return None
    try:
        r = requests.get(
            url,
            headers=_UA,
            timeout=_TIMEOUT,
            stream=True,
        )
    except Exception as e:
        log.debug("article_extract fetch %s failed: %s", url, e)
        return None
    if r.status_code != 200:
        log.debug("article_extract non-200 for %s: %s", url, r.status_code)
        return None
    # Cap response size — stream + count bytes so we don't OOM on huge pages
    chunks: list[bytes] = []
    total = 0
    try:
        for chunk in r.iter_content(chunk_size=16 * 1024):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total >= _MAX_BYTES:
                log.debug("article_extract %s exceeded max bytes (%d)", url, _MAX_BYTES)
                return None
    except Exception as e:
        log.debug("article_extract stream %s failed: %s", url, e)
        return None
    try:
        html = b"".join(chunks).decode(r.encoding or "utf-8", errors="replace")
    except Exception:
        return None
    out = extract_from_html(html, min_chars=min_chars)
    if out is None:
        return None
    out["source_url"] = url
    return out

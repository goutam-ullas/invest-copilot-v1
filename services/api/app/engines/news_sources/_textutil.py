"""Shared text-cleanup helpers for the news_sources ingesters.

RSS/news feeds frequently embed raw HTML in the title/summary fields —
Google News RSS descriptions wrap the source in `<a href="…">…</a>`,
GlobeNewswire press-release bodies arrive as `<p>…</p>` markup, and
entities like `&nbsp;`/`&amp;` litter both. Storing that markup raw in
`news_articles_raw.{headline,body_excerpt}` wastes LLM tokens, risks
confusing the Lead Analyst / advisor, and overflows UI cards.

`strip_html()` is the single normalizer applied at ingestion (in each
source's `_row_from_entry`/`_row_from_article`) and defensively on the
read path. It mirrors the frontend `apps/web/src/lib/sanitize.ts`
`stripHtml` so stored data and rendered data agree.

Never raises — bad input degrades to a best-effort string.
"""
from __future__ import annotations

import re

# Drop every tag (`<a …>`, `<p>`, `<br/>`, `<!-- … -->`, etc.) → single space.
_TAG_RE = re.compile(r"<[^>]*>")

# Named entities we decode explicitly (case-insensitive). Mirrors sanitize.ts.
_NAMED_ENTITIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"&nbsp;", re.IGNORECASE), " "),
    (re.compile(r"&amp;", re.IGNORECASE), "&"),
    (re.compile(r"&lt;", re.IGNORECASE), "<"),
    (re.compile(r"&gt;", re.IGNORECASE), ">"),
    (re.compile(r"&quot;", re.IGNORECASE), '"'),
    (re.compile(r"&(?:#0*39|apos);", re.IGNORECASE), "'"),
)

# Any remaining numeric entity (`&#8217;`, `&#x2019;`, …) → dropped, matching
# the frontend's conservative behavior (it only decodes the common named set).
_NUMERIC_ENTITY_RE = re.compile(r"&#(?:x[0-9a-f]+|\d+);", re.IGNORECASE)

_WS_RE = re.compile(r"\s+")


def strip_html(s: str | None) -> str:
    """Strip HTML tags, decode common entities, collapse whitespace.

    tags → space; `&nbsp;`/`&amp;`/`&lt;`/`&gt;`/`&quot;`/`&#39;` decoded;
    remaining numeric entities dropped; runs of whitespace collapsed to a
    single space; result trimmed.

    Returns "" for None/empty. Never raises.
    """
    if s is None:
        return ""
    try:
        out = _TAG_RE.sub(" ", str(s))
        for pat, repl in _NAMED_ENTITIES:
            out = pat.sub(repl, out)
        out = _NUMERIC_ENTITY_RE.sub("", out)
        return _WS_RE.sub(" ", out).strip()
    except Exception:
        # Best-effort fallback — never propagate.
        try:
            return str(s).strip()
        except Exception:
            return ""


def clean_or_none(s: str | None) -> str | None:
    """`strip_html` but preserves None / empties as None — convenient for
    optional fields like body_excerpt that should stay NULL when blank."""
    cleaned = strip_html(s)
    return cleaned or None

"""Section-aware SEC filing parser.

Extracts named sections (Item 1A Risk Factors, Item 7 MD&A, etc.) from
raw 10-K HTML. Used by docloader to store Item 1A as a separate
`company_docs` row with `section="ITEM_1A_RISK_FACTORS"` so the Haiku
risk-factors engine can read it directly.

Design notes
------------
SEC filings are structurally inconsistent. Item headers appear as:
- `<p><b>Item 1A. Risk Factors</b></p>`
- `<h2>ITEM 1A.&nbsp;&nbsp;RISK FACTORS</h2>`
- `<font ...><b>Item&nbsp;1A.&nbsp;&nbsp;Risk Factors</b></font>`
- Plain text on a line by itself: `ITEM 1A. RISK FACTORS`
- With surrounding commentary: `ITEM 1A — RISK FACTORS (continued)`

Strategy:
1. Normalize the HTML to plain text (preserves section headers on their own lines).
2. Use a loose regex to locate the Item 1A header line.
3. Scan forward until we hit the next section header (Item 1B, Item 2, Item 7, Item 3) OR an absolute char cap.

This deliberately returns `None` on low confidence — docloader will fall
back to its default single-row behavior. Better to skip than to write
garbage.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

log = logging.getLogger(__name__)

# Match "Item 1A." with common separators and optional "Risk Factors"
# trailing text. Case-insensitive. Matches both "Item 1A." and "ITEM 1A."
# and the nbsp variants.
#
# The "RIS\s?K" allowance handles a real HTML-to-text artifact seen on
# some large-cap filings (MSFT's 10-K, GOOGL, etc.) where the rendered
# text flows through page boundaries and the extractor inserts a stray
# space inside the word: "ITEM 1A. RIS K FACTORS" instead of "RISK".
# Similarly the factors side tolerates one optional space between
# letters in case of the same artifact.
_ITEM_1A_HEADER = re.compile(
    r"(?im)^\s*ITEM\s*[\s\u00a0]*1A\.?\s*(?:[\-\u2013\u2014:\s\u00a0]+)?\s*"
    r"R\s?I\s?S\s?K\s+F\s?A\s?C\s?T\s?O\s?R\s?S\b",
)

# Next-section markers to stop at. Item 1B is optional (Unresolved Staff
# Comments). If absent, Item 2 (Properties) is the next required header.
# We also accept Item 3, Item 7, or Part II boundaries as emergency stops.
_NEXT_SECTION = re.compile(
    r"(?im)^\s*(?:ITEM\s*[\s\u00a0]*(?:1B|2|3|7|7A)\b|PART\s+II\b)",
)

# Hard safety cap — Item 1A on the largest filings runs ~60-80k chars.
# Cap at 120k to protect against headerless scans that run away.
_MAX_ITEM_1A_CHARS = 120_000

# Minimum size for a "successful" extraction — an Item 1A section shorter
# than 2000 chars is almost certainly a false positive (probably matched
# the table of contents entry instead of the body).
_MIN_ITEM_1A_CHARS = 2_000


def _normalize_text(html_or_text: str) -> str:
    """Convert HTML to clean text preserving line breaks between block
    elements. Does NOT use BeautifulSoup's prose filter — we need the
    section headers, which are often short and would be filtered out."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:  # pragma: no cover
        return html_or_text

    # Already plain text?
    if "<" not in html_or_text[:2000]:
        return html_or_text

    soup = BeautifulSoup(html_or_text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    # Replace block-level tags with newlines so headers land on their
    # own lines. get_text("\n", strip=True) collapses runs of whitespace
    # but preserves line breaks.
    for tag in soup.find_all(["br", "p", "div", "h1", "h2", "h3", "h4",
                              "h5", "h6", "li", "tr"]):
        tag.append("\n")

    text = soup.get_text(" ", strip=False)
    # Collapse excessive whitespace/newlines but keep line boundaries.
    text = re.sub(r"[\u00a0\u2000-\u200a\u202f\u205f\u3000]+", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def extract_item_1a(html_or_text: str) -> Optional[str]:
    """Extract Item 1A Risk Factors from a 10-K filing.

    Args:
        html_or_text: Raw filing HTML or pre-extracted plain text.

    Returns:
        The Item 1A section text (2k-120k chars), or None if extraction
        could not be performed with confidence. Safe to pass through;
        caller should fall back to storing the whole filing as usual
        when None is returned.
    """
    # Sanity gate: an input smaller than the Item 1A minimum is always
    # too small to contain a valid section. A real 10-K is ~100k+ chars.
    if not html_or_text or len(html_or_text) < _MIN_ITEM_1A_CHARS:
        return None

    try:
        text = _normalize_text(html_or_text)
    except Exception as e:
        log.warning("sec_section_parser: normalization failed: %s", e)
        return None

    # Find all candidate Item 1A headers. 10-Ks typically contain at
    # least two: one in the table of contents and one at the actual
    # section. We want the LAST match before the next section header,
    # which heuristically skips the TOC match.
    matches = list(_ITEM_1A_HEADER.finditer(text))
    if not matches:
        return None

    # For each candidate, compute section length; pick the longest.
    # TOC matches are short (hit the Item 1B/Item 2 header within a few
    # hundred chars). Body matches span many pages.
    best: tuple[int, str] | None = None  # (length, extracted_text)
    for m in matches:
        start = m.end()
        # Find next section header after this match.
        next_match = _NEXT_SECTION.search(text, pos=start)
        end = next_match.start() if next_match else start + _MAX_ITEM_1A_CHARS
        section_text = text[start:end].strip()

        # Cap to safety budget.
        if len(section_text) > _MAX_ITEM_1A_CHARS:
            section_text = section_text[:_MAX_ITEM_1A_CHARS]

        if len(section_text) < _MIN_ITEM_1A_CHARS:
            continue  # too short — likely TOC match

        if best is None or len(section_text) > best[0]:
            best = (len(section_text), section_text)

    if best is None:
        return None

    return best[1]


def extract_sections(html_or_text: str) -> dict[str, str]:
    """Extract multiple named sections. Currently supports Item 1A only;
    extend with Item 7 (MD&A) when needed. Missing sections are omitted
    from the returned dict — absent key means "could not extract"."""
    out: dict[str, str] = {}
    item_1a = extract_item_1a(html_or_text)
    if item_1a:
        out["item_1a"] = item_1a
    return out

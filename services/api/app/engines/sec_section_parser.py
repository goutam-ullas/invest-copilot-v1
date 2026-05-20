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
#
# Phase Q (2026-05) \u2014 TEM's 2026-02-24 10-K renders as
#   "Item 1 A. Risk Fact ors"
# with a hard space BETWEEN the digit and the letter ("1 A" instead of
# "1A"). The original `1A\.?` was a literal 2-char match and missed
# this. Now `1\s?A\.?` mirrors the same single-space tolerance the
# letter-by-letter portion already has. Safe: still requires the
# surrounding "RISK FACTORS" tail so we don't match random "1 a"
# tokens elsewhere.
_ITEM_1A_HEADER = re.compile(
    # Phase Q (2026-05) #2 \u2014 separator class now also accepts the pipe
    # character `|`. AIG's 2025 10-K renders the section heading as
    #   "ITEM 1A | Risk Factors"
    # with a literal vertical bar. The pre-Q separator class covered
    # dashes / colon / whitespace / nbsp but not pipes, so the regex
    # fell through to TOC-only matches (which got filtered by the
    # min-chars floor). Safe to widen: the regex still requires the
    # literal "RISK FACTORS" tail.
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s\u00a0]*1\s?A\.?\s*(?:[\-\u2013\u2014:|\s\u00a0]+)?\s*"
    r"R\s?I\s?S\s?K\s+F\s?A\s?C\s?T\s?O\s?R\s?S\b",
)

# Fallback for filings (e.g. GE 2025 10-K) that drop the "Item 1A."
# prefix entirely and use a standalone "RISK FACTORS." section header,
# typically following a page break (e.g. "2025 FORM 10-K 23\n\nRISK
# FACTORS. The following discussion of the material factors..."). The
# `\.?\s+The\s+following` constraint distinguishes a section header
# from inline references like 'see "Risk Factors" in Item 1A'.
_ITEM_1A_HEADER_BARE = re.compile(
    r"(?im)^\s*RISK\s+FACTORS\.?\s+The\s+following\b",
)

# Next-section markers to stop at. Item 1B is optional (Unresolved Staff
# Comments). If absent, Item 2 (Properties) is the next required header.
# We also accept Item 3, Item 7, or Part II boundaries as emergency stops.
_NEXT_SECTION = re.compile(
    r"(?im)^\s*(?:I\s?T\s?E\s?M\s*[\s\u00a0]*(?:1B|2|3|7|7A)\b|PART\s+II\b|UNRESOLVED\s+STAFF\s+COMMENTS\b)",
)

# Item 7 — Management's Discussion and Analysis of Financial Condition
# and Results of Operations. This is THE forward-looking management
# narrative — opportunity discussion, TAM signals, strategic priorities.
# Same whitespace-tolerance for HTML-to-text extraction artifacts as 1A.
_ITEM_7_HEADER = re.compile(
    # Phase Q (2026-05) #2 \u2014 pipe `|` added to separator class. Mirrors
    # the Item 1A fix above; AIG-style filings render the heading as
    # "ITEM 7 | Management's Discussion ...".
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s\u00a0]*7\.?\s*(?:[\-\u2013\u2014:|\s\u00a0]+)?\s*"
    r"M\s?A\s?N\s?A\s?G\s?E\s?M\s?E\s?N\s?T",
)

# Fallback for Item 7: standalone "MANAGEMENT'S DISCUSSION AND ANALYSIS"
# header (any apostrophe variant). The "AND ANALYSIS" suffix
# distinguishes a section header from inline references.
_ITEM_7_HEADER_BARE = re.compile(
    r"(?im)^\s*MANAGEMENT.S\s+DISCUSSION\s+AND\s+ANALYSIS\b",
)

# Item 1 — Business. Describes business overview, products, markets,
# competition, strategy. Forward-looking TAM + strategy content.
_ITEM_1_HEADER = re.compile(
    # Phase Q (2026-05) #2 \u2014 pipe `|` added to separator class.
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s\u00a0]*1\.?\s*(?:[\-\u2013\u2014:|\s\u00a0]+)?\s*"
    r"B\s?U\s?S\s?I\s?N\s?E\s?S\s?S\b",
)

# Next-section markers for Item 7 (MD&A) — bounded by Item 7A (Market Risk)
# or Item 8 (Financial Statements) or Part III boundary.
_NEXT_SECTION_AFTER_7 = re.compile(
    r"(?im)^\s*(?:I\s?T\s?E\s?M\s*[\s\u00a0]*(?:7A|8|9|9A|9B)\b|PART\s+III\b|QUANTITATIVE\s+AND\s+QUALITATIVE\s+DISCLOSURES\b|FINANCIAL\s+STATEMENTS\s+AND\s+SUPPLEMENTARY\b)",
)

# Next-section markers for Item 1 (Business) — bounded by Item 1A.
_NEXT_SECTION_AFTER_1 = re.compile(
    r"(?im)^\s*(?:I\s?T\s?E\s?M\s*[\s ]*(?:1A|1B|2)\b|RISK\s+FACTORS\b)",
)


# ââ 20-F (foreign private issuers, e.g. TSM, BABA, BIDU, JD) ââââ
# 20-Fs use a different item structure than 10-Ks. We map:
#   Item 3.D Risk Factors -> ITEM_1A_RISK_FACTORS (so risk_factors_engine reads it)
#   Item 5   Operating and Financial Review -> ITEM_7_MDA (so opportunities_engine reads it)
#   Item 4   Information on the Company -> ITEM_1_BUSINESS
# Storing under the existing 10-K section names avoids touching the
# downstream readers.

# 20-F Item 3.D Risk Factors. The actual section heading is just
# "Risk Factors" followed by a paragraph starting "We wish", "The
# following", etc. â there is no explicit "ITEM 3.D" marker on
# TSM 20-Fs. Distinguishing-suffix style same as the 10-K bare fallback.
_ITEM_3D_HEADER_20F = re.compile(
    r"(?im)^\s*(?:\d\.\s*[A-D]\.?|\d\.[A-D]|[A-D]\.)\s+RISK\s+FACTORS\.?\s+"
    r"(?:Summary\s+of\s+Risk\s+Factors|The\s+following|The\s+risks|"
    r"The\s+risk\s+factors|We\s+wish|We\s+may|We\s+are|We\s+face|"
    r"Our\s+business|You\s+should|An\s+investment|Investing\s+in|"
    r"In\s+addition|Risks\s+(?:Related|Relating))\b",
)

# Bare-prefix variant for filings (TSM-style) that lack the letter
# prefix entirely. Same body-starter alternatives as the prefixed form.
_ITEM_3D_HEADER_20F_BARE = re.compile(
    r"(?im)^\s*RISK\s+FACTORS\.?\s+"
    r"(?:Summary\s+of\s+Risk\s+Factors|The\s+following|The\s+risks|"
    r"The\s+risk\s+factors|We\s+wish|We\s+may|We\s+are|We\s+face|"
    r"Our\s+business|You\s+should|An\s+investment|Investing\s+in|"
    r"In\s+addition|Risks\s+(?:Related|Relating))\b",
)

# Inline variant: "ITEM 3. KEY INFORMATION Risk Factors" on a single line
# (DOX-style). The body starter must follow on the next line.
_ITEM_3D_HEADER_20F_INLINE = re.compile(
    r"(?im)^\s*I\s?T\s?E\s?M\s+3\.?\s+KEY\s+INFORMATION\s+Risk\s+Factors\b",
)

# 20-F Item 4 â Information on the Company. Standard format on TSM
# and most other ADRs.
_ITEM_4_HEADER_20F = re.compile(
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s ]*4\.?\s*(?:[\-–—:\s ]+)?\s*"
    r"INFORMATION\s+ON\s+(?:THE|US)\b",
)

# 20-F Item 5 â Operating and Financial Review and Prospects (MD&A
# analog).
_ITEM_5_HEADER_20F = re.compile(
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s ]*5\.?\s*(?:[\-–—:\s ]+)?\s*"
    r"OPERATING\s+AND\s+FINANCIAL\s+REVIEW",
)

# Bare MD&A fallback for 20-Fs (e.g. RACE 2025) that drop the
# "Item 5." prefix and use a standalone MD&A heading.
_ITEM_5_HEADER_20F_BARE = re.compile(
    r"(?im)^\s*MANAGEMENT.S\s+DISCUSSION\s+AND\s+ANALYSIS\b",
)

# Next-section markers for 20-F Item 3.D (bounded by Item 4 / Item 4A).
_NEXT_SECTION_AFTER_3D_20F = re.compile(
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s ]*4(?:A)?\b",
)

# Next-section markers for 20-F Item 4 (bounded by Item 4A or Item 5).
_NEXT_SECTION_AFTER_4_20F = re.compile(
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s ]*(?:4A|5)\b",
)

# Next-section markers for 20-F Item 5 (bounded by Item 6).
_NEXT_SECTION_AFTER_5_20F = re.compile(
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s ]*(?:6|7|8)\b",
)

# Hard safety cap — Item 1A on the largest filings runs ~60-80k chars.
# Item 7 MD&A commonly runs 40-120k on mature filers. Cap at 120k.
_MAX_ITEM_1A_CHARS = 120_000
_MAX_ITEM_7_CHARS = 120_000
_MAX_ITEM_1_CHARS = 80_000
# Segment Information note: typically 3k-15k chars on real filings.
# Cap at 25k — observed MSFT 2025 segment note capture grabbed 45k
# when the end-boundary regex missed the next-section transition, and
# Haiku then reported "no table" because most of the slice was
# non-segment competition narrative. Tight cap forces precision.
_MAX_ITEM_8_SEGMENT_CHARS = 25_000

# Minimum size for a "successful" extraction — sections shorter than
# the minimum are almost certainly TOC-match false positives.
_MIN_ITEM_1A_CHARS = 2_000
_MIN_ITEM_7_CHARS = 3_000  # MD&A is always substantial on real filings
_MIN_ITEM_1_CHARS = 2_000
# Segment notes are typically ≥1.5k chars even when terse (need at
# least a 2-3 year, N-segment table).
_MIN_ITEM_8_SEGMENT_CHARS = 1_500

# 2026-05-16 — Item 8 Segment Information note header. Lives inside
# Item 8 (Notes to Consolidated Financial Statements). Common headings:
#   • "Segment Information"
#   • "Segment Reporting"
#   • "Business Segments"
#   • "Reportable Segments"
#   • "Information About Segments"
#   • "Note N — Segment Reporting" (filer-specific note number)
# The formal segment-financials table (revenue + operating income +
# capex + assets by segment) lives here, not in Item 7 MD&A. The
# segment_earnings_extractor reads this section to populate
# `company_segments.operating_income` + `.capex`.
_ITEM_8_SEGMENT_HEADER = re.compile(
    r"(?im)^\s*"
    # Optional "Note N." or "N." prefix (filer-specific numbering)
    r"(?:NOTE\s+\d+[\s\.\-:\u2013\u2014]+|\d+[\s\.\-:\u2013\u2014]+)?"
    r"(?:"
    r"SEGMENT\s+INFORMATION|"
    r"SEGMENT\s+REPORTING|"
    r"SEGMENT(?:\s+AND\s+GEOGRAPHIC)?\s+RESULTS|"
    r"BUSINESS\s+SEGMENTS|"
    r"REPORTABLE\s+SEGMENTS|"
    r"INFORMATION\s+ABOUT\s+SEGMENTS|"
    r"SEGMENT\s+AND\s+GEOGRAPHIC\s+INFORMATION|"
    r"OPERATING\s+SEGMENTS|"
    # AMZN-style variants observed in real filings
    r"SEGMENT\s+RESULTS|"
    r"INFORMATION\s+BY\s+(?:OPERATING\s+)?SEGMENT|"
    r"INFORMATION\s+BY\s+(?:OPERATING\s+)?SEGMENTS|"
    r"SEGMENT\s+AND\s+ENTERPRISE-WIDE|"
    r"SEGMENT\s+DATA"
    r")\b"
    # Filter false positives — match must NOT be immediately followed by
    # the FASB ASU 2023-07 reference ("(Topic 280)"). AAPL's accounting
    # policies section discusses "Segment Reporting (Topic 280)" and the
    # previous regex matched it instead of the actual segment note.
    r"(?!\s*\(?Topic\s+280)"
)

# End boundary for Item 8 Segment Information — the next note ("Note
# N+1: ...") OR the start of Item 9 OR a major schedule heading. Don't
# rely on a fixed note number; filers vary (AAPL Note 13, MSFT Note 17).
_NEXT_SECTION_AFTER_8_SEGMENT = re.compile(
    r"(?im)^\s*(?:"
    r"NOTE\s+\d+[\s\.\-:]"
    r"|"
    r"I\s?T\s?E\s?M\s*[\s ]*(?:9|9A|9B)\b"
    r"|"
    r"PART\s+III\b"
    r"|"
    r"REPORT\s+OF\s+INDEPENDENT"
    r"|"
    r"SCHEDULE\s+(?:I|II|III|IV|V)\b"
    r"|"
    # Common sibling-note titles that typically follow Segment
    # Information when the filer doesn't number their notes. Tightens
    # the slice on filers (like MSFT) where the regex above missed the
    # next-note transition and the slice ran into 45k+ chars of
    # unrelated content.
    r"(?:INCOME\s+TAXES|GOODWILL\s+AND\s+INTANGIBLE|PROPERTY\s+AND\s+EQUIPMENT|"
    r"PROPERTY,\s+PLANT\s+AND\s+EQUIPMENT|STOCK-BASED\s+COMPENSATION|"
    r"COMMITMENTS\s+AND\s+CONTINGENCIES|SUBSEQUENT\s+EVENTS|"
    r"EARNINGS\s+PER\s+SHARE|SHAREHOLDERS.\s+EQUITY|STOCKHOLDERS.\s+EQUITY|"
    r"FAIR\s+VALUE\s+MEASUREMENTS|DERIVATIVES?\s+AND\s+HEDGING|"
    r"LEASES|EMPLOYEE\s+BENEFIT\s+PLANS|REVENUE\s+RECOGNITION|"
    r"ACCOUNTS\s+RECEIVABLE|RELATED\s+PARTY)\b"
    r")",
)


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


def _extract_section(
    html_or_text: str,
    header_re: "re.Pattern[str]",
    next_section_re: "re.Pattern[str]",
    min_chars: int,
    max_chars: int,
) -> Optional[str]:
    """Generic "header → next-section-header" slicer.

    Used by extract_item_1a / extract_item_7 / extract_item_1. Finds
    every candidate header, slices to the next section boundary, and
    returns the LONGEST slice above the minimum (TOC entries are
    filtered by the minimum because they hit the next header within
    a few hundred chars)."""
    if not html_or_text or len(html_or_text) < min_chars:
        return None

    try:
        text = _normalize_text(html_or_text)
    except Exception as e:
        log.warning("sec_section_parser: normalization failed: %s", e)
        return None

    matches = list(header_re.finditer(text))
    if not matches:
        return None

    best: tuple[int, str] | None = None  # (length, extracted_text)
    for m in matches:
        start = m.end()
        next_match = next_section_re.search(text, pos=start)
        end = next_match.start() if next_match else start + max_chars
        section_text = text[start:end].strip()

        if len(section_text) > max_chars:
            section_text = section_text[:max_chars]

        if len(section_text) < min_chars:
            continue  # TOC match or absent body

        if best is None or len(section_text) > best[0]:
            best = (len(section_text), section_text)

    if best is None:
        return None

    return best[1]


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
    result = _extract_section(
        html_or_text,
        header_re=_ITEM_1A_HEADER,
        next_section_re=_NEXT_SECTION,
        min_chars=_MIN_ITEM_1A_CHARS,
        max_chars=_MAX_ITEM_1A_CHARS,
    )
    if result is not None:
        return result
    # Fallback for filings (e.g. GE) that drop the "Item 1A." prefix
    # and use a standalone "RISK FACTORS." heading.
    return _extract_section(
        html_or_text,
        header_re=_ITEM_1A_HEADER_BARE,
        next_section_re=_NEXT_SECTION,
        min_chars=_MIN_ITEM_1A_CHARS,
        max_chars=_MAX_ITEM_1A_CHARS,
    )


def extract_item_7(html_or_text: str) -> Optional[str]:
    """Extract Item 7 MD&A — Management's Discussion and Analysis of
    Financial Condition and Results of Operations.

    This is the primary forward-looking management narrative in a 10-K:
    strategic priorities, market/TAM commentary, segment trajectory,
    capital allocation plans. The opportunities_engine consumes this
    to produce structured bull-side signals the same way
    risk_factors_engine consumes Item 1A.

    Args:
        html_or_text: Raw filing HTML or pre-extracted plain text.

    Returns:
        The Item 7 MD&A text (3k-120k chars), or None when extraction
        could not be performed with confidence.
    """
    result = _extract_section(
        html_or_text,
        header_re=_ITEM_7_HEADER,
        next_section_re=_NEXT_SECTION_AFTER_7,
        min_chars=_MIN_ITEM_7_CHARS,
        max_chars=_MAX_ITEM_7_CHARS,
    )
    if result is not None:
        return result
    # Fallback for filings that use a standalone
    # "MANAGEMENT'S DISCUSSION AND ANALYSIS" heading without the
    # "Item 7." prefix (observed on GE 2025 10-K).
    return _extract_section(
        html_or_text,
        header_re=_ITEM_7_HEADER_BARE,
        next_section_re=_NEXT_SECTION_AFTER_7,
        min_chars=_MIN_ITEM_7_CHARS,
        max_chars=_MAX_ITEM_7_CHARS,
    )


def extract_item_1(html_or_text: str) -> Optional[str]:
    """Extract Item 1 Business — the business overview section.

    Contains forward-looking TAM, growth strategy, competitive
    positioning, product roadmap. Secondary bull-side source to
    MD&A; the opportunities engine uses both.

    Args:
        html_or_text: Raw filing HTML or pre-extracted plain text.

    Returns:
        The Item 1 Business text (2k-80k chars), or None when
        extraction could not be performed with confidence.
    """
    return _extract_section(
        html_or_text,
        header_re=_ITEM_1_HEADER,
        next_section_re=_NEXT_SECTION_AFTER_1,
        min_chars=_MIN_ITEM_1_CHARS,
        max_chars=_MAX_ITEM_1_CHARS,
    )


def _numeric_table_density(s: str) -> int:
    """Count "table-like" numeric lines in a slice. A real segment
    table has rows like `Mobility    $ 14,017    $ 6,953` — at least 3
    such rows is a strong signal we picked a real note vs accounting-
    policy boilerplate (which contains few hard numbers)."""
    # Match lines with $ amounts OR thousands-comma-separated numbers
    # of at least 3 digits. Restrict to first 4000 chars so we don't
    # reward slices that pick up tabular content far below the heading.
    head = s[:4000]
    rows = 0
    for line in head.splitlines():
        if re.search(r"\$\s*[\d,]+|\b\d{1,3}(?:,\d{3})+\b", line):
            rows += 1
    return rows


def extract_item_8_segment(html_or_text: str) -> Optional[str]:
    """Extract the Segment Information note from Item 8 (Notes to
    Consolidated Financial Statements) of a 10-K.

    Phase F (2026-05-16). Where Item 7 MD&A discusses segments in
    prose, Item 8's Segment Information note contains the canonical
    structured table: revenue + operating income + (often) capex +
    D&A + assets per segment, typically across 2-3 fiscal years.
    The `segment_earnings_extractor` reads this section to populate
    `company_segments.operating_income` + `.capex` — fields FMP
    doesn't break out at segment level.

    Selection is "best numeric-table density" rather than longest
    slice: among candidate header matches, picks the one whose first
    4000 chars contain the most table-like numeric rows. This filters
    out accounting-policy "Segment Reporting" mentions (e.g. AAPL's
    FASB ASU 2023-07 discussion) that match the heading but contain
    little numeric content.

    Args:
        html_or_text: Raw filing HTML or pre-extracted plain text.

    Returns:
        The Segment Information note text (1.5k-25k chars), or None
        when no candidate slice has table-like content.
    """
    if not html_or_text or len(html_or_text) < _MIN_ITEM_8_SEGMENT_CHARS:
        return None
    try:
        text_normalized = _normalize_text(html_or_text)
    except Exception as e:
        log.warning("sec_section_parser: Item 8 segment normalization failed: %s", e)
        return None

    matches = list(_ITEM_8_SEGMENT_HEADER.finditer(text_normalized))
    if not matches:
        return None

    # Require at least 3 numeric-table rows in the first 4000 chars of
    # the slice — strong filter against accounting-policy false matches.
    MIN_NUMERIC_ROWS = 3
    best: tuple[int, str] | None = None  # (numeric_density, slice_text)

    for m in matches:
        start = m.end()
        next_match = _NEXT_SECTION_AFTER_8_SEGMENT.search(text_normalized, pos=start)
        end = next_match.start() if next_match else start + _MAX_ITEM_8_SEGMENT_CHARS
        section_text = text_normalized[start:end].strip()
        if len(section_text) > _MAX_ITEM_8_SEGMENT_CHARS:
            section_text = section_text[:_MAX_ITEM_8_SEGMENT_CHARS]
        if len(section_text) < _MIN_ITEM_8_SEGMENT_CHARS:
            continue
        density = _numeric_table_density(section_text)
        if density < MIN_NUMERIC_ROWS:
            continue
        if best is None or density > best[0]:
            best = (density, section_text)

    return best[1] if best else None


# ─── 20-F Item 18 Segment Information (foreign filers) ──────────────
# Phase H3 (2026-05-16). 20-F's Item 18 ("Financial Statements") houses
# the Notes to Consolidated Financial Statements where segment info
# lives — mirrors 10-K Item 8's role. Some older 20-Fs use Item 17 as
# the equivalent (the FPI variant); both are accepted. The body
# heading uses the SAME alternation as 10-K Item 8 so we don't repeat
# the segment-heading list. The Topic-280 negative lookahead also
# carries over.
_ITEM_18_HEADER_20F = re.compile(
    r"(?im)^\s*"
    # Item 17 or Item 18 prefix, same separator class as other 20-F headers
    r"(?:I\s?T\s?E\s?M\s*[\s ]*(?:17|18)\.?\s*"
    r"(?:[\-–—:|\s ]+)?\s*)?"
    # OR a "Note N." prefix (used by some 20-Fs when the segment note
    # is referenced from Item 18 without re-stating Item 18 inline)
    r"(?:NOTE\s+\d+[\s\.\-:–—]+|\d+[\s\.\-:–—]+)?"
    r"(?:"
    r"SEGMENT\s+INFORMATION|"
    r"SEGMENT\s+REPORTING|"
    r"SEGMENT(?:\s+AND\s+GEOGRAPHIC)?\s+RESULTS|"
    r"BUSINESS\s+SEGMENTS|"
    r"REPORTABLE\s+SEGMENTS|"
    r"INFORMATION\s+ABOUT\s+SEGMENTS|"
    r"SEGMENT\s+AND\s+GEOGRAPHIC\s+INFORMATION|"
    r"OPERATING\s+SEGMENTS|"
    r"SEGMENT\s+RESULTS|"
    r"INFORMATION\s+BY\s+(?:OPERATING\s+)?SEGMENT|"
    r"INFORMATION\s+BY\s+(?:OPERATING\s+)?SEGMENTS|"
    r"SEGMENT\s+AND\s+ENTERPRISE-WIDE|"
    r"SEGMENT\s+DATA"
    r")\b"
    # Filter false positive: FASB ASU 2023-07 / Topic 280 reference
    r"(?!\s*\(?Topic\s+280)"
)

_NEXT_SECTION_AFTER_18_20F = re.compile(
    r"(?im)^\s*(?:"
    # Item 19 boundary
    r"I\s?T\s?E\s?M\s*[\s ]*19\b"
    r"|"
    # Next note marker
    r"NOTE\s+\d+[\s\.\-:–—]"
    r"|"
    # Auditor / schedule boundary
    r"REPORT\s+OF\s+INDEPENDENT"
    r"|"
    r"SCHEDULE\s+(?:I|II|III|IV|V)\b"
    r"|"
    # Sibling-note titles common after segment information
    r"(?:INCOME\s+TAXES|GOODWILL\s+AND\s+INTANGIBLE|PROPERTY\s+AND\s+EQUIPMENT|"
    r"PROPERTY,\s+PLANT\s+AND\s+EQUIPMENT|STOCK-BASED\s+COMPENSATION|"
    r"COMMITMENTS\s+AND\s+CONTINGENCIES|SUBSEQUENT\s+EVENTS|"
    r"EARNINGS\s+PER\s+SHARE|SHAREHOLDERS.\s+EQUITY|STOCKHOLDERS.\s+EQUITY|"
    r"FAIR\s+VALUE\s+MEASUREMENTS|DERIVATIVES?\s+AND\s+HEDGING|"
    r"LEASES|EMPLOYEE\s+BENEFIT\s+PLANS|REVENUE\s+RECOGNITION|"
    r"ACCOUNTS\s+RECEIVABLE|RELATED\s+PARTY)\b"
    r")",
)


def extract_item_18_segment_20f(html_or_text: str) -> Optional[str]:
    """Extract the Segment Information note from 20-F Item 18 (Notes
    to Consolidated Financial Statements), the foreign-filer analog
    of 10-K Item 8.

    Phase H3 (2026-05-16). Mirrors `extract_item_8_segment` verbatim —
    same numeric-table-density selection (min 3 numeric rows in first
    4000 chars), same min/max chars (1.5k–25k). Different regexes
    (accept Item 17/18 headers + sibling-note alternatives common in
    foreign filings).

    Persisted under the same `section='ITEM_8_SEGMENT_INFORMATION'`
    key as 10-K Item 8 so downstream readers don't branch on filing
    form.
    """
    if not html_or_text or len(html_or_text) < _MIN_ITEM_8_SEGMENT_CHARS:
        return None
    try:
        text_normalized = _normalize_text(html_or_text)
    except Exception as e:
        log.warning("sec_section_parser: Item 18 segment normalization failed: %s", e)
        return None

    matches = list(_ITEM_18_HEADER_20F.finditer(text_normalized))
    if not matches:
        return None

    MIN_NUMERIC_ROWS = 3
    best: tuple[int, str] | None = None

    for m in matches:
        start = m.end()
        next_match = _NEXT_SECTION_AFTER_18_20F.search(text_normalized, pos=start)
        end = next_match.start() if next_match else start + _MAX_ITEM_8_SEGMENT_CHARS
        section_text = text_normalized[start:end].strip()
        if len(section_text) > _MAX_ITEM_8_SEGMENT_CHARS:
            section_text = section_text[:_MAX_ITEM_8_SEGMENT_CHARS]
        if len(section_text) < _MIN_ITEM_8_SEGMENT_CHARS:
            continue
        density = _numeric_table_density(section_text)
        if density < MIN_NUMERIC_ROWS:
            continue
        if best is None or density > best[0]:
            best = (density, section_text)

    return best[1] if best else None


def extract_sections(html_or_text: str) -> dict[str, str]:
    """Extract multiple named sections. Missing sections are omitted
    from the returned dict — absent key means "could not extract"."""
    out: dict[str, str] = {}
    item_1a = extract_item_1a(html_or_text)
    if item_1a:
        out["item_1a"] = item_1a
    item_7 = extract_item_7(html_or_text)
    if item_7:
        out["item_7"] = item_7
    item_1 = extract_item_1(html_or_text)
    if item_1:
        out["item_1"] = item_1
    item_8_seg = extract_item_8_segment(html_or_text)
    if item_8_seg:
        out["item_8_segment"] = item_8_seg
    return out


# ── 20-F extractors (foreign private issuers) ───────────────────────

def extract_item_3d_risk_factors_20f(html_or_text: str) -> Optional[str]:
    """Extract 20-F Item 3.D Risk Factors. Result is mapped to the
    same downstream contract as 10-K Item 1A (risk_factors_engine
    reads from `section='ITEM_1A_RISK_FACTORS'` rows regardless of
    underlying form)."""
    # Try the prefixed form first (most common: "D. Risk Factors",
    # "3.D RISK FACTORS").
    result = _extract_section(
        html_or_text,
        header_re=_ITEM_3D_HEADER_20F,
        next_section_re=_NEXT_SECTION_AFTER_3D_20F,
        min_chars=_MIN_ITEM_1A_CHARS,
        max_chars=_MAX_ITEM_1A_CHARS,
    )
    if result is not None:
        return result
    # Bare form (TSM-style: "Risk Factors" without letter/digit prefix).
    result = _extract_section(
        html_or_text,
        header_re=_ITEM_3D_HEADER_20F_BARE,
        next_section_re=_NEXT_SECTION_AFTER_3D_20F,
        min_chars=_MIN_ITEM_1A_CHARS,
        max_chars=_MAX_ITEM_1A_CHARS,
    )
    if result is not None:
        return result
    # Inline form (DOX-style: "ITEM 3. KEY INFORMATION Risk Factors"
    # on a single line).
    return _extract_section(
        html_or_text,
        header_re=_ITEM_3D_HEADER_20F_INLINE,
        next_section_re=_NEXT_SECTION_AFTER_3D_20F,
        min_chars=_MIN_ITEM_1A_CHARS,
        max_chars=_MAX_ITEM_1A_CHARS,
    )


def extract_item_5_mda_20f(html_or_text: str) -> Optional[str]:
    """Extract 20-F Item 5 Operating and Financial Review (MD&A
    analog). Maps to ITEM_7_MDA downstream."""
    result = _extract_section(
        html_or_text,
        header_re=_ITEM_5_HEADER_20F,
        next_section_re=_NEXT_SECTION_AFTER_5_20F,
        min_chars=_MIN_ITEM_7_CHARS,
        max_chars=_MAX_ITEM_7_CHARS,
    )
    if result is not None:
        return result
    # Bare fallback for filings (e.g. RACE 2025) that omit the
    # "Item 5." prefix and use a standalone MD&A heading.
    return _extract_section(
        html_or_text,
        header_re=_ITEM_5_HEADER_20F_BARE,
        next_section_re=_NEXT_SECTION_AFTER_5_20F,
        min_chars=_MIN_ITEM_7_CHARS,
        max_chars=_MAX_ITEM_7_CHARS,
    )


def extract_item_4_business_20f(html_or_text: str) -> Optional[str]:
    """Extract 20-F Item 4 Information on the Company (Business
    analog). Maps to ITEM_1_BUSINESS downstream."""
    return _extract_section(
        html_or_text,
        header_re=_ITEM_4_HEADER_20F,
        next_section_re=_NEXT_SECTION_AFTER_4_20F,
        min_chars=_MIN_ITEM_1_CHARS,
        max_chars=_MAX_ITEM_1_CHARS,
    )


# ── 10-Q quarterly MD&A (A9 — 2026-05-20) ────────────────────────────
#
# 10-Q filings contain a Part I, Item 2 "Management's Discussion and
# Analysis of Financial Condition and Results of Operations" — the
# quarterly analog of 10-K Item 7. The body text format is identical
# (forward-looking MD&A: recent-quarter performance, segment commentary,
# guidance updates, outlook). The difference is just the item number
# (Item 2 in 10-Q vs Item 7 in 10-K) and section structure (Part I in
# 10-Q vs single body in 10-K).
#
# Until now docloader's section-extraction block was gated to 10-K +
# 20-F only, leaving 10-Q MD&A in the raw FILING blob unparsed. This
# extractor lets us pull Item 2 from 10-Qs so opportunities_engine
# can refresh its bull-side signals on a quarterly cadence instead of
# 6-12 months between annual reports.

# 10-Q Part I Item 2 — Management's Discussion and Analysis.
# AAPL 10-Q sample heading: "Item 2. Management's Discussion and
# Analysis of Financial Condition and Results of Operations"
# Same whitespace-tolerance + separator-class as Item 7 in 10-K.
_ITEM_2_HEADER_10Q = re.compile(
    r"(?im)^\s*I\s?T\s?E\s?M\s*[\s ]*2\.?\s*(?:[\-–—:|\s ]+)?\s*"
    r"M\s?A\s?N\s?A\s?G\s?E\s?M\s?E\s?N\s?T",
)

# Fallback for 10-Qs that use a bare "MANAGEMENT'S DISCUSSION AND
# ANALYSIS" heading without the "Item 2." prefix.
_ITEM_2_HEADER_10Q_BARE = re.compile(
    r"(?im)^\s*MANAGEMENT.S\s+DISCUSSION\s+AND\s+ANALYSIS\b",
)

# Next-section markers for 10-Q Item 2 — bounded by Item 3 (Quantitative
# and Qualitative Disclosures), Item 4 (Controls and Procedures), or
# Part II.
_NEXT_SECTION_AFTER_2_10Q = re.compile(
    r"(?im)^\s*(?:I\s?T\s?E\s?M\s*[\s ]*(?:3|4)\b|PART\s+II\b|"
    r"QUANTITATIVE\s+AND\s+QUALITATIVE\s+DISCLOSURES\b|"
    r"CONTROLS\s+AND\s+PROCEDURES\b)",
)

# Char budget — same range as Item 7 since the content is the same
# type of MD&A prose. Mature filers sometimes run shorter on 10-Qs
# (quarterly delta vs full-year retrospective) — relax the min.
_MIN_ITEM_2_10Q_CHARS = 2_000
_MAX_ITEM_2_10Q_CHARS = 120_000


def extract_item_2_mda_10q(html_or_text: str) -> Optional[str]:
    """Extract 10-Q Part I, Item 2 — Management's Discussion and
    Analysis of Financial Condition and Results of Operations.

    The quarterly equivalent of 10-K Item 7. Contains:
    - Recent-quarter performance vs prior-year quarter
    - Segment-level revenue + margin commentary
    - Forward-looking outlook (often more specific than the annual)
    - Guidance updates (when management chooses to comment)

    A9 (2026-05-20) — unblocks `opportunities_engine` to refresh
    bull-side signals on a quarterly cadence, closing the 6-12 month
    structural staleness window between annual 10-Ks.

    Args:
        html_or_text: Raw 10-Q filing HTML or pre-extracted plain text.

    Returns:
        The Item 2 MD&A text (2k-120k chars), or None when extraction
        could not be performed with confidence.
    """
    result = _extract_section(
        html_or_text,
        header_re=_ITEM_2_HEADER_10Q,
        next_section_re=_NEXT_SECTION_AFTER_2_10Q,
        min_chars=_MIN_ITEM_2_10Q_CHARS,
        max_chars=_MAX_ITEM_2_10Q_CHARS,
    )
    if result is not None:
        return result
    # Fallback: bare "Management's Discussion and Analysis" heading.
    return _extract_section(
        html_or_text,
        header_re=_ITEM_2_HEADER_10Q_BARE,
        next_section_re=_NEXT_SECTION_AFTER_2_10Q,
        min_chars=_MIN_ITEM_2_10Q_CHARS,
        max_chars=_MAX_ITEM_2_10Q_CHARS,
    )

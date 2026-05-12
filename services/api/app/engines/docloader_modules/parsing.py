from __future__ import annotations

import re
from typing import Any

import bs4


XBRL_LIKE = re.compile(r"^[A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+$")
MOSTLY_SYMBOLS = re.compile(r"^[^A-Za-z]*$")


def safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        s = str(value).strip()
        if not s:
            return None
        neg = False
        if s.startswith("(") and s.endswith(")"):
            neg = True
            s = s[1:-1].strip()
        s = s.replace(",", "").replace("%", "")
        s = re.sub(r"[^0-9eE+.\-]", "", s)
        if not s:
            return None
        val = float(s)
        return -val if neg else val
    except Exception:
        return None


def looks_like_prose(text: str) -> bool:
    s = (text or "").strip()
    if len(s) < 80:
        return False
    if XBRL_LIKE.match(s):
        return False
    if "http://fasb.org/" in s.lower():
        return False
    if s.count(" ") < 8:
        return False
    if MOSTLY_SYMBOLS.match(s):
        return False
    letters = sum(ch.isalpha() for ch in s)
    if letters / max(1, len(s)) < 0.35:
        return False
    return True


def extract_text_from_html(
    html: str,
    *,
    parser: str,
    max_content_chars: int,
    strip_nuls: callable,
) -> str:
    if not html:
        return ""

    strainer = bs4.SoupStrainer(["p", "div", "span", "li", "td", "th", "caption"])
    if html.lstrip().startswith("<?xml"):
        soup = bs4.BeautifulSoup(html, "lxml-xml", parse_only=strainer)
    else:
        soup = bs4.BeautifulSoup(html, parser, parse_only=strainer)

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    out_lines: list[str] = []
    total = 0
    # Phase Q (2026-05) — bumped from 4000 to 25000. AIG's 2025 10-K
    # (and modern iXBRL filings generally) has 12368 stripped_strings of
    # which only 576 pass `looks_like_prose`. The prose body starts past
    # raw-string position 4000 because the XBRL contexts / TOC / page
    # headers consume the first ~4000 strings. The pre-Q cap forced
    # `extract_text_from_html` to return "" for those filings — the
    # FILING-section row then failed the MIN_CONTENT_CHARS gate and ALL
    # three Item-section extractors also returned None because they
    # operate downstream of the same iteration logic.
    #
    # 25000 is enough headroom for current filings (max observed in
    # universe sample = 12368) while still bounding worst-case
    # iteration time. The `total >= max_content_chars` short-circuit
    # below caps actual work in the common case where prose is dense.
    max_strings = 25000

    for i, s in enumerate(soup.stripped_strings):
        if i >= max_strings:
            break
        if not s or len(s) < 40:
            continue
        if total >= max_content_chars:
            break

        piece = s.strip()
        if not looks_like_prose(piece):
            continue

        remaining = max_content_chars - total
        if len(piece) > remaining:
            piece = piece[:remaining]

        out_lines.append(piece)
        total += len(piece) + 1

        if total >= max_content_chars:
            break

    return strip_nuls("\n".join(out_lines)) or ""

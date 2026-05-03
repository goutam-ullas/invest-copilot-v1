"""Atlanta Fed GDPNow nowcast scraper.

The Atlanta Fed publishes the GDPNow real-GDP tracking model:
- as a slide deck at /-/media/documents/cqer/researchcq/gdpnow/RealGDPTrackingSlides.pdf
- as a public RSS feed at /rss/GDPNow whose item descriptions follow a
  stable pattern: "The GDPNow model estimate for real GDP growth ...
  in the <ordinal> quarter of YYYY is X.X percent on <Month Day>"

The RSS feed is the preferred path because it is structured, fast,
and never 404s (unlike `RealGDPTrackingSlides.pdf` which the Atlanta
Fed periodically renames). We attempt RSS first and fall back to PDF
only if the feed is unavailable. Failures return `{"ok": False, ...}`
rather than raising.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import date, datetime
from typing import Any

log = logging.getLogger(__name__)

GDPNOW_PDF_URL = (
    "https://www.atlantafed.org/-/media/documents/cqer/"
    "researchcq/gdpnow/RealGDPTrackingSlides.pdf"
)
GDPNOW_RSS_URL = "https://www.atlantafed.org/rss/GDPNow"
GDPNOW_REQUEST_TIMEOUT = float(os.getenv("GDPNOW_REQUEST_TIMEOUT", "30.0"))


def fetch_gdpnow(
    *,
    url_override: str | None = None,
    rss_url_override: str | None = None,
    prefer_rss: bool = True,
) -> dict[str, Any]:
    """Fetch + parse the GDPNow nowcast.

    Strategy: try the structured RSS feed first (stable URL + simple regex),
    then fall back to the slide-deck PDF when RSS is unavailable.

    Returns:
        {
            "ok": bool,
            "as_of_date": "YYYY-MM-DD",  # release date of the latest item
            "current_quarter_value": float | None,
            "current_quarter_label": str | None,  # e.g. "2026 Q2"
            "next_quarter_value": float | None,
            "next_quarter_label": str | None,
            "url": str,
            "source": "rss" | "pdf",
            "reason": str (only when ok=False),
        }
    """
    if prefer_rss:
        rss_result = fetch_gdpnow_rss(url_override=rss_url_override)
        if rss_result.get("ok"):
            return rss_result
        log.info(
            "gdpnow rss path failed (%s); falling back to PDF",
            rss_result.get("reason"),
        )

    return _fetch_gdpnow_pdf(url_override=url_override)


def fetch_gdpnow_rss(*, url_override: str | None = None) -> dict[str, Any]:
    """Fetch + parse the latest GDPNow RSS item."""
    url = url_override or GDPNOW_RSS_URL
    try:
        import requests
        resp = requests.get(url, timeout=GDPNOW_REQUEST_TIMEOUT)
    except Exception as e:
        log.warning("gdpnow rss fetch failed: %s", e)
        return {
            "ok": False, "url": url, "source": "rss",
            "reason": f"request_error:{e}",
        }
    if resp.status_code != 200:
        return {
            "ok": False, "url": url, "source": "rss",
            "reason": f"http_{resp.status_code}",
        }
    return parse_gdpnow_rss(resp.text, url=url)


def _fetch_gdpnow_pdf(*, url_override: str | None = None) -> dict[str, Any]:
    """Legacy PDF-based fetch path. Kept as a fallback."""
    url = url_override or GDPNOW_PDF_URL
    try:
        import requests
        resp = requests.get(url, timeout=GDPNOW_REQUEST_TIMEOUT)
    except Exception as e:
        log.warning("gdpnow pdf fetch failed: %s", e)
        return {"ok": False, "url": url, "source": "pdf", "reason": f"request_error:{e}"}

    if resp.status_code != 200:
        return {
            "ok": False, "url": url, "source": "pdf",
            "reason": f"http_{resp.status_code}",
        }

    parsed = parse_gdpnow_pdf(resp.content, url=url)
    parsed.setdefault("source", "pdf")
    return parsed


# ---------------------------------------------------------------------------
# RSS parsing
# ---------------------------------------------------------------------------

_RSS_ITEM_RE = re.compile(r"<item>(?P<body>.*?)</item>", re.IGNORECASE | re.DOTALL)
_RSS_PUBDATE_RE = re.compile(r"<pubDate>(?P<v>.*?)</pubDate>", re.IGNORECASE | re.DOTALL)
_RSS_DESCRIPTION_RE = re.compile(
    r"<description>(?P<v>.*?)</description>", re.IGNORECASE | re.DOTALL,
)
_ORDINAL_QUARTER_RE = re.compile(
    r"\b(first|second|third|fourth)\s+quarter\s+of\s+(20\d{2})\b",
    re.IGNORECASE,
)
_PERCENT_VALUE_RE = re.compile(
    r"is\s+(-?\d+\.\d+)\s*percent",
    re.IGNORECASE,
)
_ORDINAL_TO_QUARTER = {
    "first": 1, "second": 2, "third": 3, "fourth": 4,
}


def parse_gdpnow_rss(rss_xml: str, *, url: str | None = None) -> dict[str, Any]:
    """Parse the GDPNow RSS feed body into the canonical result shape.

    Atlanta Fed item descriptions look like:

        "The GDPNow model estimate for real GDP growth (seasonally
        adjusted annual rate) in the second quarter of 2026 is 3.7
        percent on April 30."

    We pull the first item with a parseable description (newest first)
    and extract `<value>`, `<quarter label>`, `<release date>`. When a
    second following item references a different quarter we surface
    that as the "next quarter" value to keep parity with the PDF
    parser.
    """
    if not rss_xml or not rss_xml.strip():
        return {
            "ok": False, "url": url, "source": "rss",
            "reason": "empty_content",
        }

    items = _RSS_ITEM_RE.findall(rss_xml)
    if not items:
        return {
            "ok": False, "url": url, "source": "rss",
            "reason": "no_items",
        }

    current_value: float | None = None
    current_label: str | None = None
    current_as_of: str | None = None
    next_value: float | None = None
    next_label: str | None = None

    for body in items:
        desc_match = _RSS_DESCRIPTION_RE.search(body)
        if not desc_match:
            continue
        description = desc_match.group("v") or ""
        # Use only the headline sentence so we don't accidentally pick up
        # percentages from secondary commentary like "0.8 percentage points
        # above the final GDPNow nowcast". Split on `. ` (period + space) so
        # decimal points inside "3.7" aren't treated as sentence boundaries.
        headline = re.split(r"\.\s", description.strip(), maxsplit=1)[0]

        qtr_match = _ORDINAL_QUARTER_RE.search(headline)
        pct_match = _PERCENT_VALUE_RE.search(headline)
        if not qtr_match or not pct_match:
            continue

        try:
            value = float(pct_match.group(1))
        except (TypeError, ValueError):
            continue

        quarter_num = _ORDINAL_TO_QUARTER[qtr_match.group(1).lower()]
        label = f"{qtr_match.group(2)} Q{quarter_num}"

        if current_value is None:
            current_value = value
            current_label = label
            pub_match = _RSS_PUBDATE_RE.search(body)
            if pub_match:
                current_as_of = _parse_pubdate_to_iso(pub_match.group("v") or "")
            continue

        # Surface the most recent prior-quarter print as `next_quarter` —
        # this preserves the legacy two-row output even though the RSS
        # feed itself is single-quarter-per-item.
        if label != current_label and next_value is None:
            next_value = value
            next_label = label
            break

    if current_value is None:
        return {
            "ok": False, "url": url, "source": "rss",
            "reason": "no_parseable_item",
        }

    return {
        "ok": True,
        "as_of_date": current_as_of or date.today().isoformat(),
        "current_quarter_value": current_value,
        "current_quarter_label": current_label,
        "next_quarter_value": next_value,
        "next_quarter_label": next_label,
        "url": url,
        "source": "rss",
    }


_PUBDATE_FORMATS = (
    "%a, %d %b %Y %H:%M:%S %Z",   # Thu, 30 Apr 2026 10:26:00 EST
    "%a, %d %b %Y %H:%M:%S %z",   # numeric tz
    "%a, %d %b %Y %H:%M %Z",
    "%a, %d %b %Y",
)


def _parse_pubdate_to_iso(raw: str) -> str | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    for fmt in _PUBDATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    # Last-ditch: pull a `DD Mon YYYY` substring.
    m = re.search(r"\b(\d{1,2})\s+([A-Za-z]{3})\s+(20\d{2})\b", raw)
    if not m:
        return None
    try:
        return datetime.strptime(
            f"{m.group(1)} {m.group(2)} {m.group(3)}", "%d %b %Y",
        ).date().isoformat()
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# PDF parsing (legacy fallback)
# ---------------------------------------------------------------------------


def parse_gdpnow_pdf(content: bytes, *, url: str | None = None) -> dict[str, Any]:
    """Parse the GDPNow PDF bytes for the headline tracking value(s)."""
    if not content:
        return {"ok": False, "url": url, "source": "pdf", "reason": "empty_content"}

    try:
        import pdfplumber
        import io
    except Exception as e:  # pragma: no cover
        return {
            "ok": False, "url": url, "source": "pdf",
            "reason": f"pdfplumber_unavailable:{e}",
        }

    try:
        text_chunks: list[str] = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages[:3]:  # headline numbers live on the first slides
                t = page.extract_text() or ""
                if t.strip():
                    text_chunks.append(t)
    except Exception as e:
        return {
            "ok": False, "url": url, "source": "pdf",
            "reason": f"pdfplumber_error:{e}",
        }

    full_text = "\n".join(text_chunks)
    return _parse_gdpnow_text(full_text, url=url)


_QUARTER_LABEL_RE = re.compile(
    r"\b(20\d{2})\s*(?:Q|Quarter\s*)([1-4])\b", re.IGNORECASE
)
_PCT_RE = re.compile(r"(-?\d+\.\d+)\s*(?:%|percent)?")
_RELEASE_DATE_RE = re.compile(
    r"(January|February|March|April|May|June|July|August|"
    r"September|October|November|December)\s+(\d{1,2}),?\s+(20\d{2})",
    re.IGNORECASE,
)


def _parse_gdpnow_text(full_text: str, *, url: str | None) -> dict[str, Any]:
    if not full_text.strip():
        return {"ok": False, "url": url, "source": "pdf", "reason": "no_text"}

    current_value: float | None = None
    current_label: str | None = None
    next_value: float | None = None
    next_label: str | None = None

    lines = full_text.split("\n")
    for line in lines:
        if "gdpnow" not in line.lower():
            continue
        pct_match = _PCT_RE.search(line)
        qtr_match = _QUARTER_LABEL_RE.search(line)
        if pct_match and qtr_match:
            try:
                val = float(pct_match.group(1))
            except (TypeError, ValueError):
                continue
            label = f"{qtr_match.group(1)} Q{qtr_match.group(2)}"
            if current_value is None:
                current_value = val
                current_label = label
            elif label != current_label and next_value is None:
                next_value = val
                next_label = label

    if current_value is None:
        for i, line in enumerate(lines):
            qtr_match = _QUARTER_LABEL_RE.search(line)
            if not qtr_match:
                continue
            window = " ".join(lines[i : i + 3])
            pct_match = _PCT_RE.search(window)
            if not pct_match:
                continue
            try:
                current_value = float(pct_match.group(1))
                current_label = f"{qtr_match.group(1)} Q{qtr_match.group(2)}"
                break
            except (TypeError, ValueError):
                continue

    if current_value is None:
        return {
            "ok": False, "url": url, "source": "pdf",
            "reason": "no_tracking_value_parsed",
        }

    as_of = _extract_release_date(full_text)

    return {
        "ok": True,
        "as_of_date": as_of,
        "current_quarter_value": current_value,
        "current_quarter_label": current_label,
        "next_quarter_value": next_value,
        "next_quarter_label": next_label,
        "url": url,
        "source": "pdf",
    }


_MONTH_NUM = {
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12",
}


def _extract_release_date(text: str) -> str | None:
    m = _RELEASE_DATE_RE.search(text)
    if not m:
        return None
    month = _MONTH_NUM.get(m.group(1).lower())
    if not month:
        return None
    day = m.group(2).zfill(2)
    year = m.group(3)
    return f"{year}-{month}-{day}"

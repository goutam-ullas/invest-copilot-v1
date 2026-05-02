"""Atlanta Fed GDPNow nowcast scraper.

The Atlanta Fed publishes the GDPNow real-GDP tracking model on
their /-/media/documents/cqer/researchcq/gdpnow/ slide deck (PDF).
There is no stable JSON endpoint; the slides PDF is the only
machine-readable artefact they emit.

This scraper is best-effort: it pulls the headline real-GDP
tracking number for the current quarter (and the next quarter if
it appears on the deck). Everything is wrapped — failures return
`{"ok": False, ...}` rather than raising.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

log = logging.getLogger(__name__)

GDPNOW_PDF_URL = (
    "https://www.atlantafed.org/-/media/documents/cqer/"
    "researchcq/gdpnow/RealGDPTrackingSlides.pdf"
)
GDPNOW_REQUEST_TIMEOUT = float(os.getenv("GDPNOW_REQUEST_TIMEOUT", "30.0"))


def fetch_gdpnow(*, url_override: str | None = None) -> dict[str, Any]:
    """Fetch + parse the GDPNow tracking slides.

    Returns:
        {
            "ok": bool,
            "as_of_date": "YYYY-MM-DD",  # release date of the deck (best-effort)
            "current_quarter_value": float | None,
            "current_quarter_label": str | None,  # e.g. "2026 Q2"
            "next_quarter_value": float | None,
            "next_quarter_label": str | None,
            "url": str,
            "reason": str (only when ok=False),
        }
    """
    url = url_override or GDPNOW_PDF_URL
    try:
        import requests
        resp = requests.get(url, timeout=GDPNOW_REQUEST_TIMEOUT)
    except Exception as e:
        log.warning("gdpnow fetch failed: %s", e)
        return {"ok": False, "url": url, "reason": f"request_error:{e}"}

    if resp.status_code != 200:
        return {
            "ok": False,
            "url": url,
            "reason": f"http_{resp.status_code}",
        }

    return parse_gdpnow_pdf(resp.content, url=url)


def parse_gdpnow_pdf(content: bytes, *, url: str | None = None) -> dict[str, Any]:
    """Parse the GDPNow PDF bytes for the headline tracking value(s)."""
    if not content:
        return {"ok": False, "url": url, "reason": "empty_content"}

    try:
        import pdfplumber
        import io
    except Exception as e:  # pragma: no cover
        return {"ok": False, "url": url, "reason": f"pdfplumber_unavailable:{e}"}

    try:
        text_chunks: list[str] = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages[:3]:  # headline numbers live on the first slides
                t = page.extract_text() or ""
                if t.strip():
                    text_chunks.append(t)
    except Exception as e:
        return {"ok": False, "url": url, "reason": f"pdfplumber_error:{e}"}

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
        return {"ok": False, "url": url, "reason": "no_text"}

    # Look for "GDPNow" sentences near a percent value.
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

    # Fallback: scan all lines for the first standalone tracking number
    # following a "GDP" or quarter label cue.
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
        return {"ok": False, "url": url, "reason": "no_tracking_value_parsed"}

    as_of = _extract_release_date(full_text)

    return {
        "ok": True,
        "as_of_date": as_of,
        "current_quarter_value": current_value,
        "current_quarter_label": current_label,
        "next_quarter_value": next_value,
        "next_quarter_label": next_label,
        "url": url,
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
